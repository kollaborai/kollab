// @vitest-environment jsdom
// #2232: the reply under a /goal message is the slash command's answer, not the goal's end. A successful
// `/goal <objective>` returns as soon as the goal is created, so it must not say the goal completed.
import { act, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { afterEach, describe, expect, it } from "vitest";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore, type LocalGoalReply } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { Thread } from "../src/components/assistant-ui/thread";
import { MediaImageProvider } from "../src/components/media/media-view";
import type { EngineApi } from "../src/api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
Element.prototype.scrollTo = () => {};

const row = (id: string, text: string): ChatRow => ({
  id, seq: 1, kind: "input", role: "user", turn_id: null, status: "done",
  parts: [{ type: "text", text }], created_at: "2026-12-06T00:00:00Z",
});

function liveStore(rows: ChatRow[], goalReplies: Record<string, LocalGoalReply>): LiveStore {
  const snap = { rows, inputs: {}, running: false, connection: "live" as const, hasEarlier: false, olderStatus: "idle" as const,
    goalReplies } as ChatSnapshot;
  const noop = async () => {};
  return { get rows() { return snap.rows; }, subscribe: () => () => {}, getSnapshot: () => snap, send: noop, sendNow: noop,
    cancel: noop, stop: noop, loadOlder: noop, retry: () => {}, checkGoalReply: () => {}, start: () => {},
    dispose: () => {} } as unknown as LiveStore;
}

function Runtime({ store, children }: { store: LiveStore; children: ReactNode }) {
  const snap = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const repository = useMemo(() => toRepository(snap.rows), [snap.rows]);
  const runtime = useExternalStoreRuntime({ messageRepository: repository, isRunning: false, onNew: async () => {} });
  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

const roots: Root[] = [];
afterEach(() => {
  for (const r of roots.splice(0)) act(() => r.unmount());
  document.body.innerHTML = "";
});

function replyFor(reply: LocalGoalReply): HTMLElement | null {
  const id = "goal-input";
  const store = liveStore([row(id, "/goal inspect the build")], { [id]: reply });
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  roots.push(root);
  const api = { request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi;
  act(() => {
    root.render(
      <ChatStoreProvider store={store}>
        <MediaImageProvider api={api}>
          <Runtime store={store}><Thread commands={[]} /></Runtime>
        </MediaImageProvider>
      </ChatStoreProvider>,
    );
  });
  return container.querySelector<HTMLElement>('[data-slot="kollab_goal-reply"]');
}

describe("goal command reply label (#2232)", () => {
  it("a successful /goal reply shows its text and does not say the goal completed", () => {
    const reply = replyFor({ state: "complete", success: true, message: "goal abc created — turn 1 scheduled" });
    expect(reply?.textContent).toContain("goal abc created — turn 1 scheduled");
    expect(reply?.textContent).not.toContain("Goal completed");
    expect(reply?.getAttribute("role")).toBe("status");
  });

  it("a failed /goal reply still says it failed", () => {
    const reply = replyFor({ state: "complete", success: false, message: "no goal to pause" });
    expect(reply?.textContent).toContain("Goal failed");
    expect(reply?.getAttribute("role")).toBe("alert");
  });
});
