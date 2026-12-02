// @vitest-environment jsdom
import { act, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "../src/chat-store";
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

const input: ChatRow = {
  id: "queued-1515",
  seq: 1,
  kind: "input",
  role: "user",
  turn_id: null,
  status: "done",
  parts: [{ type: "text", text: "wait for cleanup" }],
  created_at: "2026-11-25T00:00:00Z",
};
const reason = "Queue dispatch is unavailable; the message remains queued.";
const roots: Root[] = [];
const containers: HTMLElement[] = [];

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

afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  containers.splice(0).forEach((container) => container.remove());
  vi.unstubAllGlobals();
});

describe("queued Send Now cancellation feedback (#1515)", () => {
  it("shows the server's reason when a queued message cannot be admitted", async () => {
    const snapshot = {
      rows: [input],
      inputs: { [input.id]: { id: input.id, state: "queued", turn_id: null } },
      running: true,
      connection: "live",
      hasEarlier: false,
      olderStatus: "idle",
      goalReplies: {},
    } as ChatSnapshot;
    const store = {
      subscribe: (_listener: () => void) => () => {},
      getSnapshot: () => snapshot,
      sendNow: vi.fn(async () => {
        throw new Error(reason);
      }),
      send: vi.fn(async () => {}),
      cancel: vi.fn(async () => {}),
      stop: vi.fn(async () => {}),
      loadOlder: vi.fn(async () => {}),
      retry: vi.fn(),
      checkGoalReply: vi.fn(),
    } as unknown as LiveStore;
    const container = document.createElement("div");
    document.body.appendChild(container);
    containers.push(container);
    const root = createRoot(container);
    roots.push(root);
    act(() => {
      root.render(
        <ChatStoreProvider store={store}>
          <MediaImageProvider api={{ request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi}>
            <Runtime store={store}>
              <Thread commands={[]} />
            </Runtime>
          </MediaImageProvider>
        </ChatStoreProvider>,
      );
    });

    const sendNow = [...container.querySelectorAll("button")].find(
      (button) => button.textContent?.trim() === "Send Now",
    );
    expect(sendNow).toBeTruthy();
    await act(async () => {
      sendNow?.click();
    });

    await vi.waitFor(() => {
      expect(container.querySelector('[role="alert"]')?.textContent).toContain(reason);
    });
  });
});
