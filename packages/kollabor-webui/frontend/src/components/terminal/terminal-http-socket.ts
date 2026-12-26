import { inPhoneApp } from "@/utils/page-route";
import { codeFetch } from "@/lib/code-fetch";

type SocketHandler<T> = ((event: T) => void) | null;

export interface TerminalSocket {
  readonly readyState: number;
  onopen: SocketHandler<Event>;
  onmessage: SocketHandler<MessageEvent<string>>;
  onclose: SocketHandler<CloseEvent>;
  onerror: SocketHandler<Event>;
  send(data: string): void;
  setPollingEnabled?(enabled: boolean): void;
  close(code?: number): void;
}

type LinkResponse = { data?: { link?: unknown }; success?: boolean; ok?: boolean };
type PollResponse = { ack?: unknown; messages?: unknown; closed?: unknown };

const CONNECTING = 0;
const OPEN = 1;
const CLOSING = 2;
const CLOSED = 3;

async function readJson<T>(path: string, method: string, sessionId: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await codeFetch(path, {
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    ...(signal ? { signal } : {}),
  }, { sessionId, root: "" });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { error?: { message?: unknown }; detail?: unknown } | null;
    const message = payload?.error?.message ?? payload?.detail;
    throw new Error(typeof message === "string" ? message : `Terminal request failed (${response.status}).`);
  }
  return (await response.json()) as T;
}

export class TerminalHttpSocket implements TerminalSocket {
  readyState = CONNECTING;
  onopen: SocketHandler<Event> = null;
  onmessage: SocketHandler<MessageEvent<string>> = null;
  onclose: SocketHandler<CloseEvent> = null;
  onerror: SocketHandler<Event> = null;

  private link: string | null = null;
  private ack: number | null = null;
  private queue: string[] = [];
  private flushPromise: Promise<void> | null = null;
  private closed = false;
  private failed = false;
  private pollingEnabled = true;
  private pollController: AbortController | null = null;
  private get pageHidden(): boolean {
    return typeof document !== "undefined" && document.hidden;
  }

  private readonly handleVisibilityChange = () => {
    if (this.pageHidden) {
      this.pollController?.abort();
    } else if (!this.closed && !this.failed && this.readyState === OPEN) {
      void this.poll();
    }
  };

  constructor(private readonly sessionId: string) {
    if (typeof document !== "undefined")
      document.addEventListener("visibilitychange", this.handleVisibilityChange);
    void this.start();
  }

  send(raw: string): void {
    if (this.closed || this.readyState >= CLOSING) return;
    try {
      const message = JSON.parse(raw) as { type?: unknown };
      if (message.type === "auth") return;
    } catch {
      // Preserve the WebSocket contract: the server decides how to handle raw client text.
    }
    this.queue.push(raw);
    void this.flush();
  }

  close(code = 1000): void {
    if (this.closed || this.readyState >= CLOSING) return;
    this.readyState = CLOSING;
    this.pollController?.abort();
    void this.finish(code);
  }

  setPollingEnabled(enabled: boolean): void {
    if (this.pollingEnabled === enabled) return;
    this.pollingEnabled = enabled;
    if (!enabled) this.pollController?.abort();
    else if (!this.pageHidden && !this.closed && !this.failed && this.readyState === OPEN) void this.poll();
  }

  private async start(): Promise<void> {
    try {
      const response = await readJson<LinkResponse>("/terminal/links", "POST", this.sessionId);
      const link = response.data?.link;
      if (typeof link !== "string" || !link) throw new Error("Terminal link response was invalid.");
      this.link = link;
      if (this.closed) {
        await this.deleteLink();
        this.emitClose(1000);
        return;
      }
      this.readyState = OPEN;
      this.onopen?.(new Event("open"));
      await this.flush();
      if (!this.closed && !this.failed && this.readyState < CLOSING) void this.poll();
    } catch {
      this.fail();
    }
  }

  private async flush(): Promise<void> {
    if (this.flushPromise) return this.flushPromise;
    if (!this.link || this.closed || !this.queue.length) return;
    const link = this.link;
    const batch = this.queue.splice(0);
    this.flushPromise = (async () => {
      try {
        const response = await readJson<PollResponse>(`/terminal/links/${encodeURIComponent(link)}/messages`, "POST", this.sessionId, { messages: batch });
        this.deliver(response);
      } catch {
        this.fail();
      }
    })();
    await this.flushPromise;
    this.flushPromise = null;
    if (!this.closed && this.queue.length) await this.flush();
  }

  private async poll(): Promise<void> {
    if (!this.pollingEnabled || this.pageHidden || this.pollController || this.closed || this.failed) return;
    const controller = new AbortController();
    this.pollController = controller;
    try {
      while (!this.closed && !this.failed && this.pollingEnabled && this.readyState < CLOSING && this.link && !this.pageHidden) {
        try {
          const response = await readJson<PollResponse>(`/terminal/links/${encodeURIComponent(this.link)}/poll`, "POST", this.sessionId, { ack: this.ack }, controller.signal);
          if (typeof response.ack === "number" && Number.isSafeInteger(response.ack)) this.ack = response.ack;
          this.deliver(response);
        } catch {
          if (!this.closed && !controller.signal.aborted) this.fail();
          return;
        }
      }
    } finally {
      if (this.pollController === controller) this.pollController = null;
      if (controller.signal.aborted && this.pollingEnabled && !this.pageHidden && !this.closed && !this.failed && this.readyState === OPEN)
        void this.poll();
    }
  }

  /** Hands the answer's messages to the hook. `closed` is the bridge saying what a WebSocket says by closing. */
  private deliver(response: PollResponse): void {
    for (const message of Array.isArray(response.messages) ? response.messages : []) {
      if (!this.closed && message && typeof message === "object")
        this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(message) }));
    }
    if (response.closed === true) this.fail();
  }

  private async finish(code: number): Promise<void> {
    await this.flush();
    if (typeof document !== "undefined")
      document.removeEventListener("visibilitychange", this.handleVisibilityChange);
    await this.deleteLink();
    this.emitClose(code);
  }

  private async deleteLink(): Promise<void> {
    if (!this.link) return;
    const link = this.link;
    this.link = null;
    try {
      await readJson(`/terminal/links/${encodeURIComponent(link)}`, "DELETE", this.sessionId);
    } catch {
      if (!this.failed) this.fail();
    }
  }

  private fail(): void {
    if (this.failed || this.closed) return;
    this.failed = true;
    if (typeof document !== "undefined")
      document.removeEventListener("visibilitychange", this.handleVisibilityChange);
    this.pollController?.abort();
    this.readyState = CLOSING;
    this.onerror?.(new Event("error"));
    this.closed = true;
    this.readyState = CLOSED;
    this.onclose?.(new CloseEvent("close", { code: 1006 }));
    void this.deleteLink();
  }

  private emitClose(code: number): void {
    if (this.closed) return;
    this.closed = true;
    this.readyState = CLOSED;
    this.onclose?.(new CloseEvent("close", { code }));
  }
}

/**
 * The browser's own WebSocket, also through the web UI's /engine proxy on another device. A phone page uses it
 * only when its PhoneLink tunnel carries sockets; without that it uses the HTTP link.
 */
export function createTerminalSocket(url: string, sessionId: string): TerminalSocket {
  const absolute = /^wss?:\/\//i.test(url);
  const tunneled = typeof window !== "undefined" &&
    (window as Window & { __KOLLAB_PHONE_WS__?: boolean }).__KOLLAB_PHONE_WS__ === true;
  const phoneProxy = absolute && new URL(url).pathname.startsWith("/engine/") &&
    typeof location !== "undefined" && inPhoneApp(location.pathname);
  if (!tunneled && (!absolute || phoneProxy)) return new TerminalHttpSocket(sessionId);
  const socketConstructor = typeof window !== "undefined" ? window.WebSocket : WebSocket;
  return new socketConstructor(url);
}
