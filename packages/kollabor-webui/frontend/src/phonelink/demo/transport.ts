import type { InputRequest } from "@/chat-stream";
import { demoFixture } from "./fixture";

export const DEMO_BANNER_TEXT = "Demo — pair your computer to run real agents.";
/** The demo agent's answer to every message: nothing runs here, and pairing is how it does. */
export const DEMO_REPLY_TEXT =
  "This is a sample workspace, so nothing runs here. Pair a computer and your agents will do this on your own files.";
export const DEMO_TERMINAL_TEXT = "This terminal is a sample.\r\nPair a computer to run commands.";

type FetchInput = RequestInfo | URL;
type FetchInit = RequestInit;
type DemoWindow = Window & typeof globalThis & {
  __KOLLAB_PHONE_WS__?: boolean;
  __KOLLAB_DEMO_DIAGNOSTICS__?: {
    fixtureFetches: string[];
    unhandledFetches: string[];
    socketUrls: string[];
    unhandledSockets: string[];
    writes: string[];
  };
};

const jsonResponse = (body: unknown, status = 200): Response => new Response(JSON.stringify(body), {
  status,
  headers: { "Content-Type": "application/json; charset=utf-8" },
});

function requestUrl(input: FetchInput, init: FetchInit | undefined, origin: string): URL {
  const value = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  return new URL(value, origin);
}

function requestMethod(input: FetchInput, init?: FetchInit): string {
  if (init?.method) return init.method.toUpperCase();
  if (typeof Request !== "undefined" && input instanceof Request) return input.method.toUpperCase();
  return "GET";
}

function requestSignal(input: FetchInput, init?: FetchInit): AbortSignal | undefined {
  if (init?.signal) return init.signal;
  if (typeof Request !== "undefined" && input instanceof Request) return input.signal;
  return undefined;
}

type PushEvent = (event: unknown) => void;

/** `open`, when given, holds this stream's push for as long as the stream is open. */
function streamResponse(event: unknown | null, signal?: AbortSignal, open?: Set<PushEvent>): Response {
  const encoder = new TextEncoder();
  let controllerRef: ReadableStreamDefaultController<Uint8Array> | null = null;
  const push: PushEvent = (next) => controllerRef?.enqueue(encoder.encode(`data: ${JSON.stringify(next)}\n\n`));
  const close = () => {
    open?.delete(push);
    try { controllerRef?.close(); } catch { /* already closed */ }
  };
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controllerRef = controller;
      open?.add(push);
      if (event !== null) push(event);
      if (signal?.aborted) close();
      else signal?.addEventListener("abort", close, { once: true });
    },
    cancel() {
      signal?.removeEventListener("abort", close);
      close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-store" } });
}

type SocketHandlers = {
  onWrite: () => void;
  onSocket: (url: string, supported: boolean) => void;
};

class DemoSocket extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  readonly CONNECTING = DemoSocket.CONNECTING;
  readonly OPEN = DemoSocket.OPEN;
  readonly CLOSING = DemoSocket.CLOSING;
  readonly CLOSED = DemoSocket.CLOSED;
  readonly url: string;
  readonly protocol = "";
  readonly extensions = "";
  binaryType: BinaryType = "blob";
  bufferedAmount = 0;
  readyState = DemoSocket.CONNECTING;
  onopen: ((this: WebSocket, ev: Event) => unknown) | null = null;
  onmessage: ((this: WebSocket, ev: MessageEvent) => unknown) | null = null;
  onerror: ((this: WebSocket, ev: Event) => unknown) | null = null;
  onclose: ((this: WebSocket, ev: CloseEvent) => unknown) | null = null;
  private opened = false;
  private explained = false;

  constructor(url: string, private readonly fixture: typeof demoFixture, private readonly handlers: SocketHandlers) {
    super();
    this.url = url;
    const parsed = new URL(url, "http://store.invalid");
    const supported = parsed.pathname === `/sessions/${fixture.session.session_id}/code/terminal`;
    handlers.onSocket(url, supported);
    queueMicrotask(() => {
      if (this.readyState !== DemoSocket.CONNECTING) return;
      if (!supported) {
        this.emitError();
        this.close(1000, "unsupported demo socket");
        return;
      }
      this.readyState = DemoSocket.OPEN;
      this.opened = true;
      const event = new Event("open");
      this.dispatchEvent(event);
      this.onopen?.call(this as unknown as WebSocket, event);
    });
  }

  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void {
    if (this.readyState !== DemoSocket.OPEN || typeof data !== "string") {
      this.handlers.onWrite();
      return;
    }
    let message: { type?: unknown };
    try { message = JSON.parse(data) as { type?: unknown }; }
    catch { this.handlers.onWrite(); return; }
    if (message.type === "auth" || message.type === "resize" || message.type === "close") return;
    if (message.type === "input") {
      this.handlers.onWrite();
      if (!this.explained) this.emitMessage({ type: "output", seq: 1, data: `\r\n${DEMO_TERMINAL_TEXT}\r\n` });
      this.explained = true;
      return;
    }
    if (message.type !== "open" || this.opened !== true) {
      this.handlers.onWrite();
      return;
    }
    this.opened = false;
    queueMicrotask(() => {
      if (this.readyState !== DemoSocket.OPEN) return;
      this.emitMessage({ type: "ready", sessionId: this.fixture.terminal.sessionId });
      this.emitMessage({ type: "output", seq: 0, data: this.fixture.terminal.transcript });
    });
  }

  close(code = 1000, reason = ""): void {
    if (this.readyState >= DemoSocket.CLOSING) return;
    this.readyState = DemoSocket.CLOSING;
    queueMicrotask(() => {
      this.readyState = DemoSocket.CLOSED;
      const event = typeof CloseEvent === "undefined"
        ? Object.assign(new Event("close"), { code, reason, wasClean: code === 1000 }) as CloseEvent
        : new CloseEvent("close", { code, reason, wasClean: code === 1000 });
      this.dispatchEvent(event);
      this.onclose?.call(this as unknown as WebSocket, event);
    });
  }

  private emitMessage(message: unknown): void {
    const event = new MessageEvent("message", { data: JSON.stringify(message) });
    this.dispatchEvent(event);
    this.onmessage?.call(this as unknown as WebSocket, event);
  }

  private emitError(): void {
    const event = new Event("error");
    this.dispatchEvent(event);
    this.onerror?.call(this as unknown as WebSocket, event);
  }
}

/** A fixture-backed transport that never calls the browser's original fetch or WebSocket. */
export class DemoTransport {
  readonly fixtureFetches: string[] = [];
  readonly unhandledFetches: string[] = [];
  readonly socketUrls: string[] = [];
  readonly unhandledSockets: string[] = [];
  readonly writes: string[] = [];
  /** The sample chat plus what was typed in this demo. Lost when the demo closes. */
  private chatEvent = demoFixture.chatEvent;
  private readonly chatStreams = new Set<PushEvent>();
  private restoreFetch: (() => void) | null = null;
  private restoreSocket: (() => void) | null = null;

  constructor(
    private readonly origin: string,
    private readonly onWriteAttempt: () => void = () => {},
  ) {}

  async fetch(input: FetchInput, init?: FetchInit): Promise<Response> {
    const url = requestUrl(input, init, this.origin);
    const method = requestMethod(input, init);
    const path = url.pathname;
    const signal = requestSignal(input, init);
    if (signal?.aborted) throw new DOMException("The operation was aborted.", "AbortError");

    // The mascot saves its rendered headshot in the background (#2628). The demo keeps
    // nothing, and this is not something the person did, so it is accepted quietly.
    if (method === "PUT" && path === "/agents/headshot") return new Response(null, { status: 204 });
    if (method === "POST" && path === `/sessions/${demoFixture.session.session_id}/inputs`) {
      this.answer(JSON.parse(String(init?.body)) as InputRequest);
      return jsonResponse({ ok: true }, 202);
    }
    // The Git page reads with POST too.
    if (method === "POST" && path === `/sessions/${demoFixture.session.session_id}/code/git`) {
      const { action } = JSON.parse(String(init?.body)) as { action: string };
      if (action in demoFixture.git)
        return jsonResponse({ success: true, data: demoFixture.git[action as keyof typeof demoFixture.git] });
    }
    if (method !== "GET" && method !== "HEAD") {
      this.writes.push(`${method} ${path}`);
      try { this.onWriteAttempt(); } catch { /* a notice must never make an attempted write throw */ }
      return jsonResponse({ detail: "This demo is read-only. Pair a computer to run real agents." }, 403);
    }

    const endpoint = `${path}${url.search}`;
    const fixture = this.fixtureResponse(path, url.searchParams, signal);
    if (fixture) {
      this.fixtureFetches.push(`${method} ${endpoint}`);
      return fixture;
    }

    this.unhandledFetches.push(`${method} ${endpoint}`);
    return jsonResponse({ detail: "This is not in the demo. Pair a computer to use it." }, 404);
  }

  /** Adds the message and the demo agent's answer to the chat, and sends it to every open chat stream. */
  private answer({ id, text, attachments = [] }: InputRequest): void {
    const { data } = this.chatEvent;
    if (!data.rows.some((row) => row.id === id)) {
      const turn_id = `demo-turn-${id}`;
      const row = { turn_id, status: "completed", created_at: new Date().toISOString() };
      this.chatEvent = {
        ...this.chatEvent,
        data: {
          ...data,
          rows: [
            ...data.rows,
            {
              ...row, id, seq: data.next_seq, kind: "input", role: "user",
              parts: [{ type: "text", text }, ...attachments.map(({ data_url: url }) => ({ type: "image" as const, url }))],
            },
            {
              ...row, id: `${turn_id}-reply`, seq: data.next_seq + 1, kind: "reply", role: "assistant",
              parts: [{ type: "text", text: DEMO_REPLY_TEXT }],
            },
          ],
          next_seq: data.next_seq + 2,
          turns: [...data.turns, { turn_id, state: "ended", input_ids: [id] }],
          inputs: [...data.inputs, { id, state: "ended", turn_id, outcome: "completed" }],
        },
      };
    }
    for (const push of this.chatStreams) push(this.chatEvent);
  }

  createWebSocket(url: string): WebSocket {
    const onWriteAttempt = this.onWriteAttempt;
    return new DemoSocket(url, demoFixture, {
      onWrite: () => {
        this.writes.push("WebSocket input");
        try { onWriteAttempt(); } catch { /* a notice must never make an attempted write throw */ }
      },
      onSocket: (socketUrl, supported) => {
        this.socketUrls.push(socketUrl);
        if (!supported) this.unhandledSockets.push(socketUrl);
      },
    }) as unknown as WebSocket;
  }

  install(target: DemoWindow = window as DemoWindow): void {
    if (this.restoreFetch || this.restoreSocket) return;
    const originalFetch = target.fetch;
    const originalWebSocket = target.WebSocket;
    const onWriteAttempt = this.onWriteAttempt;
    const writes = this.writes;
    const socketUrls = this.socketUrls;
    const unhandledSockets = this.unhandledSockets;
    target.fetch = ((input: FetchInput, init?: FetchInit) => this.fetch(input, init)) as typeof fetch;
    class StoreDemoWebSocket extends DemoSocket {
      constructor(url: string, _protocols?: string | string[]) {
        super(url, demoFixture, {
          onWrite: () => {
            writes.push("WebSocket input");
            try { onWriteAttempt(); } catch { /* a notice must never make an attempted write throw */ }
          },
          onSocket: (socketUrl, supported) => {
            socketUrls.push(socketUrl);
            if (!supported) unhandledSockets.push(socketUrl);
          },
        });
      }
    }
    target.WebSocket = StoreDemoWebSocket as unknown as typeof WebSocket;
    // The iPhone app's address is tauri://localhost, so the Terminal cannot tell from it that it has a socket.
    target.__KOLLAB_PHONE_WS__ = true;
    target.__KOLLAB_DEMO_DIAGNOSTICS__ = {
      fixtureFetches: this.fixtureFetches,
      unhandledFetches: this.unhandledFetches,
      socketUrls: this.socketUrls,
      unhandledSockets: this.unhandledSockets,
      writes: this.writes,
    };
    this.restoreFetch = () => { target.fetch = originalFetch; };
    this.restoreSocket = () => {
      target.WebSocket = originalWebSocket;
      delete target.__KOLLAB_PHONE_WS__;
    };
  }

  restore(): void {
    this.restoreFetch?.();
    this.restoreSocket?.();
    this.restoreFetch = null;
    this.restoreSocket = null;
  }

  private fixtureResponse(path: string, query: URLSearchParams, signal?: AbortSignal): Response | null {
    if (path === "/api/config") return jsonResponse({ ...demoFixture.config, engine_url: this.origin });
    if (path === "/sessions") return jsonResponse(demoFixture.sessions);
    if (path === `/sessions/${demoFixture.session.session_id}`) return jsonResponse(demoFixture.session);
    if (path === "/agents" || path === "/agents/bundles")
      return jsonResponse(path.endsWith("/bundles") ? demoFixture.agentBundles : demoFixture.agentPool);
    if (path === `/agents/bundles/${demoFixture.session.agent}`) return jsonResponse(demoFixture.agentDefinition);
    if (path === "/tools") return jsonResponse(demoFixture.agentTools);
    if (path === "/skills") return jsonResponse({ skills: [], count: 0 });
    // The sample bundles have no assigned types. Keep the dock fully offline.
    if (path === "/agent-types") return jsonResponse({ types: [], count: 0 });
    if (path === "/agents/appearance") return jsonResponse(demoFixture.boot.agentAppearance);
    // No installed mascot library in the sample workspace (#2628 added the route).
    if (path === "/agents/mascots") return jsonResponse({ catalogRevision: "demo", items: [], errors: [] });
    // Voice is on the sample computer: the microphone says that this is a demo and offers no download.
    if (path === "/voice/setup")
      return jsonResponse({ state: "ready", problem: null, downloaded: 1, total: 1, seconds_left: null, parts: {}, computer: "", voice: "Carter" });
    // The sample computer is not halted.
    if (path === "/network/halt/connect-halt")
      return jsonResponse({ panel: "connect-halt", title: "Halt and Resume", kind: "picker", rows: [] });
    if (path === "/rosters") return jsonResponse(demoFixture.boot.rosters);
    if (path === "/profiles") return jsonResponse(demoFixture.profiles);
    if (path === "/profiles/choices") return jsonResponse(demoFixture.boot.profileChoices);
    if (path === "/loadouts") return jsonResponse(demoFixture.loadouts);
    if (path === "/mcp/servers") return jsonResponse(demoFixture.boot.mcpServers);
    if (path === "/media") return jsonResponse(demoFixture.boot.media);
    if (path === `/sessions/${demoFixture.session.session_id}/commands`)
      return jsonResponse({ session_id: demoFixture.session.session_id, commands: [] });
    if (path === `/sessions/${demoFixture.session.session_id}/artifacts`)
      return jsonResponse({ session_id: demoFixture.session.session_id, artifacts: [] });
    if (path === `/sessions/${demoFixture.session.session_id}/mcp`)
      return jsonResponse(demoFixture.boot.sessionMcp);
    if (path === `/sessions/${demoFixture.session.session_id}/state`)
      return jsonResponse(demoFixture.boot.sessionState);
    if (path === `/sessions/${demoFixture.session.session_id}/context`)
      return jsonResponse(demoFixture.boot.sessionContext);
    if (path === `/sessions/${demoFixture.session.session_id}/permissions`)
      return jsonResponse({ pending_prompts: [], approval_mode: "ask" });
    if (path === `/sessions/${demoFixture.session.session_id}/events`) return streamResponse(null, signal);
    if (path === `/sessions/${demoFixture.session.session_id}/stream`)
      return streamResponse(this.chatEvent, signal, this.chatStreams);
    if (path === `/sessions/${demoFixture.session.session_id}/history`)
      return jsonResponse(demoFixture.historyPage);
    if (path === `/sessions/${demoFixture.session.session_id}/code/folders`)
      return jsonResponse({ success: true, data: { folders: [{ path: demoFixture.files.workspace, branch: "sample" }], default: demoFixture.files.workspace } });
    if (path === `/sessions/${demoFixture.session.session_id}/code/settings`)
      return jsonResponse({ success: true, data: { shell: "/bin/sh" } });
    if (path === `/sessions/${demoFixture.session.session_id}/code/terminal/env`)
      return jsonResponse({ success: true, data: demoFixture.terminal.env });
    if (path === `/sessions/${demoFixture.session.session_id}/code/fs/tree`)
      return jsonResponse({ success: true, data: { tree: demoFixture.files.tree } });
    if (path === `/sessions/${demoFixture.session.session_id}/code/fs/list`) {
      const folder = query.get("path") ?? demoFixture.files.workspace;
      const entries = folder === `${demoFixture.files.workspace}/src`
        ? demoFixture.files.sourceEntries
        : demoFixture.files.entries;
      return jsonResponse({ success: true, data: { path: folder, parent: demoFixture.files.workspace, entries, next: null } });
    }
    if (path === `/sessions/${demoFixture.session.session_id}/code/fs/file`) {
      const content = query.get("path")?.endsWith("reload.py")
        ? demoFixture.files.content
        : "# Sample workspace\n\nA small example used by the bundled phone demo.\n";
      return jsonResponse({ success: true, data: { content, version: "demo-file-1", mtime: 0 } });
    }
    if (path === `/sessions/${demoFixture.session.session_id}/code/fs/git-status`)
      return jsonResponse({ success: true, data: { status: {} } });
    if (path === `/sessions/${demoFixture.session.session_id}/code/folders/browse`)
      return jsonResponse({ success: true, data: { path: demoFixture.files.workspace, parent: "", folders: [] } });
    return null;
  }
}
