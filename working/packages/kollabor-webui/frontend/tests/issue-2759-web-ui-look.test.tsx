// @vitest-environment jsdom
import { act, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { Thread } from "../src/components/assistant-ui/thread";
import { SessionContextMeter } from "../src/components/shell/SessionContextMeter";
import type { EngineApi, SessionContext } from "../src/api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
Element.prototype.scrollTo = () => {};

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

function Runtime({ store, children }: { store: LiveStore; children: ReactNode }) {
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const repository = useMemo(() => toRepository(snapshot.rows), [snapshot.rows]);
  const runtime = useExternalStoreRuntime({
    messageRepository: repository,
    isRunning: snapshot.running,
    onNew: async () => {},
    onCancel: async () => {},
  });
  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

function liveStore(rows: ChatRow[]): LiveStore {
  const snapshot = {
    rows,
    inputs: {},
    running: false,
    connection: "live",
    hasEarlier: false,
    olderStatus: "idle",
    goalReplies: {},
  } as ChatSnapshot;
  const noop = async () => {};
  return {
    subscribe: () => () => {},
    getSnapshot: () => snapshot,
    send: noop,
    sendNow: noop,
    cancel: noop,
    stop: noop,
    loadOlder: noop,
    retry: () => {},
    checkGoalReply: () => {},
  } as unknown as LiveStore;
}

const api = {
  getSessionContext: vi.fn(async () => ({
    used: null,
    window: null,
    hard_cap: null,
    threshold: null,
    threshold_source: "automatic",
    estimated: false,
    status: "unavailable",
    source: "acp",
  } as SessionContext)),
} as unknown as EngineApi;

describe("web UI look (#2759)", () => {
  it("uses Title Case for Guided Setup", () => {
    const app = readFileSync(resolve(process.cwd(), "src/App.tsx"), "utf8");
    expect(app).toMatch(/Guided\s+Setup/);
    expect(app).not.toMatch(/Guided\s+setup/);
  });

  it("keeps the full Context explanation reachable without truncating the row", async () => {
    await act(async () => root.render(<SessionContextMeter api={api} sessionId="s1" />));
    const row = host.querySelector<HTMLButtonElement>("button");
    expect(row?.textContent).toContain("Unavailable");
    expect(row?.textContent).toContain("Context usage is unavailable");
    expect(row?.getAttribute("aria-description")).toBe("Context usage is unavailable");
    expect(row?.querySelector("span[title='Context usage is unavailable']")).toBeTruthy();
  });

  it("uses standard radii for the composer and user bubble without changing composer layout", () => {
    const row: ChatRow = {
      id: "user-row",
      seq: 1,
      kind: "input",
      role: "user",
      turn_id: null,
      status: "done",
      parts: [{ type: "text", text: "hello" }],
      created_at: "2026-12-01T00:00:00Z",
    };
    const store = liveStore([row]);
    act(() => {
      root.render(
        <ChatStoreProvider store={store}>
          <Runtime store={store}>
            <Thread commands={[]} />
          </Runtime>
        </ChatStoreProvider>,
      );
    });

    const composer = host.querySelector<HTMLElement>('[data-slot="aui_composer-shell"]');
    const bubble = host.querySelector<HTMLElement>(".aui-user-message-content");
    expect(host.querySelector<HTMLElement>(".aui-thread-root")?.style.getPropertyValue("--composer-radius")).toBe("var(--radius-md)");
    expect(composer?.className).toContain("w-full");
    expect(host.querySelector(".aui-composer-row")?.className).toContain("gap-1.5");
    expect(bubble?.className).toContain("rounded-md");
    expect(bubble?.className).not.toContain("rounded-xl");
  });
});
