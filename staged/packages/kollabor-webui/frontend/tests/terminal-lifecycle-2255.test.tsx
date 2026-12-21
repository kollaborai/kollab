// @vitest-environment jsdom
import { act, createElement, useEffect, useRef } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  HISTORY_TRUNCATED_NOTICE,
  type TerminalWsConnection,
} from "../src/components/terminal/use-terminal-ws-connection";

// Mounts the production TerminalView and useTerminalWsConnection against a fake socket.
// Only the network edge (socket factory, code-fetch) and the xterm canvas are replaced.

class FakeSocket {
  readyState = 0;
  onopen: ((e: Event) => void) | null = null;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onclose: ((e: CloseEvent) => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  sent: Array<Record<string, unknown>> = [];
  closeCode: number | undefined;
  constructor(readonly engineSessionId: string) {}
  send(raw: string): void {
    this.sent.push(JSON.parse(raw));
  }
  close(code?: number): void {
    this.closeCode = code;
    this.readyState = 3;
  }
  open(): void {
    this.readyState = 1;
    this.onopen?.(new Event("open"));
  }
  receive(message: Record<string, unknown>): void {
    this.onmessage?.({ data: JSON.stringify(message) } as MessageEvent<string>);
  }
  types(): unknown[] {
    return this.sent.map((m) => m.type);
  }
}

const sockets: FakeSocket[] = [];

vi.mock("../src/components/terminal/terminal-http-socket", () => ({
  createTerminalSocket: (_url: string, engineSessionId: string) => {
    const socket = new FakeSocket(engineSessionId);
    sockets.push(socket);
    return socket;
  },
}));

vi.mock("../src/lib/code-fetch", () => ({
  codeTerminalUrl: async () => "ws://engine/code/terminal",
  codeToken: async () => "token",
  codeFetch: async () => ({ ok: false }),
  setCodeSession: () => 1,
  unwrapCodeData: (payload: unknown) => payload,
}));

// xterm needs a canvas jsdom lacks: the stand-in subscribes through the real connection and prints text.
vi.mock("../src/components/terminal/terminal-viewer", () => ({
  TerminalViewer: ({ connection }: { connection: TerminalWsConnection }) => {
    const ref = useRef<HTMLPreElement>(null);
    const { onOutput } = connection;
    useEffect(
      () =>
        onOutput((data) => {
          if (ref.current) ref.current.textContent += data;
        }),
      [onOutput],
    );
    return createElement("pre", { ref, "data-viewer": "" });
  },
}));

import { TerminalView } from "../src/components/terminal/TerminalView";

const notice = {} as never;
let host: HTMLDivElement;
let root: Root;

async function settle(): Promise<void> {
  for (let i = 0; i < 4; i++) await act(async () => {});
}

async function show(session: string, workspace = "/repo", device = ""): Promise<void> {
  await act(async () =>
    root.render(
      createElement(TerminalView, {
        key: `${session}:${device}:${workspace}`,
        sessionId: session,
        device,
        workspace,
        daemonNotice: notice,
      }),
    ),
  );
  await settle();
}

async function attach(socket: FakeSocket, shellId: string): Promise<void> {
  await act(async () => {
    socket.open();
    socket.receive({ type: "ready", sessionId: shellId });
  });
}

async function output(socket: FakeSocket, data: string, seq: number): Promise<void> {
  await act(async () => socket.receive({ type: "output", data, seq }));
}

const viewerText = (): string =>
  host.querySelector("[data-viewer]")?.textContent ?? "";

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
  sockets.length = 0;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("terminal lifecycle (#2255)", () => {
  it("A to B to A reattaches A's shell, replays its output and never shows B's", async () => {
    await show("life-a");
    const a = sockets[0];
    await attach(a, "shell-a");
    await output(a, "A-one\r\n", 0);
    expect(viewerText()).toBe("A-one\r\n");

    await show("life-b");
    expect(sockets).toHaveLength(2);
    const b = sockets[1];
    expect(b.engineSessionId).toBe("life-b");
    await attach(b, "shell-b");
    await output(b, "B-one\r\n", 0);
    expect(viewerText()).toBe("B-one\r\n");
    // A's view was unmounted, not closed: its shell was not ended and keeps collecting output.
    expect(a.types()).not.toContain("close");
    expect(a.closeCode).toBeUndefined();
    await output(a, "A-two\r\n", 1);

    await show("life-a");
    expect(sockets).toHaveLength(2); // no new shell and no new socket for A
    expect(viewerText()).toBe("A-one\r\nA-two\r\n");
    expect(viewerText()).not.toContain("B-one");

    await output(a, "A-three\r\n", 2);
    expect(viewerText()).toBe("A-one\r\nA-two\r\nA-three\r\n");
  });

  it("keeps two agents isolated when they share a workspace and a device", async () => {
    await show("same-a", "/shared", "mac");
    await attach(sockets[0], "shell-1");
    await output(sockets[0], "from-a", 0);
    await show("same-b", "/shared", "mac");
    expect(sockets).toHaveLength(2);
    await attach(sockets[1], "shell-2");
    await output(sockets[1], "from-b", 0);

    expect(viewerText()).toBe("from-b");
    // Each shell opened fresh: B never asked to resume A's shell.
    const open = sockets[1].sent.find((m) => m.type === "open");
    expect(open).toBeDefined();
    expect(open?.sessionId).toBeUndefined();
    await show("same-a", "/shared", "mac");
    expect(viewerText()).toBe("from-a");
  });

  it("explicit close ends the shell and leaves nothing to reattach to", async () => {
    await show("close-a");
    const first = sockets[0];
    await attach(first, "shell-old");
    await output(first, "stale output", 0);

    await act(async () => {
      host.querySelector<HTMLButtonElement>('button[aria-label="Close Terminal 1"]')?.click();
    });
    await settle();
    expect(first.types()).toContain("close");
    expect(first.closeCode).toBe(1000);
    expect(host.querySelector("[data-viewer]")).toBeNull();

    await show("close-b");
    await show("close-a");
    // The closed tab is not resurrected and its socket is not reopened.
    expect(sockets.filter((s) => s.engineSessionId === "close-a")).toEqual([first]);
    expect(viewerText()).not.toContain("stale output");
    // Late frames on the ended socket go nowhere.
    await output(first, "ghost", 1);
    expect(viewerText()).not.toContain("ghost");
  });

  it("Retry after the shell exits starts a new shell instead of reusing the ended one", async () => {
    await show("retry-a");
    const first = sockets[0];
    await attach(first, "shell-old");
    await output(first, "stale output", 0);
    await act(async () => first.receive({ type: "exit" }));
    expect(host.textContent).toContain("Shell ended.");

    await act(async () => {
      [...host.querySelectorAll("button")].find((b) => b.textContent === "Retry")?.click();
    });
    await settle();
    expect(sockets).toHaveLength(2);
    const second = sockets[1];
    await attach(second, "shell-new");
    expect(second.sent.find((m) => m.type === "open")?.sessionId).toBeUndefined();
    expect(viewerText()).not.toContain("stale output");
    await output(second, "fresh", 0);
    expect(viewerText()).toBe("fresh");
  });

  it("replays only the newest 256000 characters after one oversized frame", async () => {
    await show("big-a");
    const a = sockets[0];
    await attach(a, "shell-big");
    await output(a, "H".repeat(100_000) + "M".repeat(200_000) + "END", 0);
    await show("big-b");
    await show("big-a");
    const text = viewerText();
    expect(text.startsWith(HISTORY_TRUNCATED_NOTICE)).toBe(true);
    expect(text).toHaveLength(HISTORY_TRUNCATED_NOTICE.length + 256_000);
    expect(text.endsWith("END")).toBe(true);
    // 300003 characters came in; the oldest 44003 (all "H") are gone, 55997 "H" remain.
    expect(text.split("H").length - 1).toBe(55_997);
  });

  it("says so on reattach when multi-chunk history overflowed, only for that terminal", async () => {
    await show("trunc-a");
    const a = sockets[0];
    await attach(a, "shell-trunc");
    for (const [seq, ch] of ["1", "2", "3"].entries()) await output(a, ch.repeat(100_000), seq);
    await show("trunc-b");
    const b = sockets[1];
    await attach(b, "shell-b");
    await output(b, "B-only", 0);
    expect(viewerText()).toBe("B-only"); // B never overflowed: no notice

    await show("trunc-a");
    expect(sockets).toHaveLength(2);
    const text = viewerText();
    expect(text.startsWith(HISTORY_TRUNCATED_NOTICE)).toBe(true);
    const replay = text.slice(HISTORY_TRUNCATED_NOTICE.length);
    expect(replay).toBe("2".repeat(100_000) + "3".repeat(100_000)); // oldest chunk dropped, order kept
    expect(replay.length).toBeLessThanOrEqual(256_000);
    expect(replay).not.toContain("B-only");

    await show("trunc-b");
    expect(viewerText()).toBe("B-only");
  });

  it("shows no notice when nothing was dropped", async () => {
    await show("fits-a");
    await attach(sockets[0], "shell-fits");
    await output(sockets[0], "small\r\n", 0);
    await show("fits-b");
    await show("fits-a");
    expect(viewerText()).toBe("small\r\n");
  });

  it("unmounting the view without closing does not send close", async () => {
    await show("keep-a");
    const a = sockets[0];
    await attach(a, "shell-keep");
    await act(async () => root.render(createElement("div")));
    expect(a.types()).not.toContain("close");
    expect(a.closeCode).toBeUndefined();
  });
});
