// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "@/chat-store";
import type { ChatRow } from "@/chat-stream";
import { QueuePanel } from "@/components/web-queue/QueuePanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const roots: Root[] = [];
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
});

it("shows the safe dispatch reason when queue-panel Send Now is refused", async () => {
  const row: ChatRow = {
    id: "queued-1515", seq: 1, kind: "input", role: "user", turn_id: null, status: "done",
    parts: [{ type: "text", text: "queued" }], created_at: "2026-11-25T00:00:00Z",
  };
  const snapshot = {
    rows: [row], inputs: { [row.id]: { id: row.id, state: "queued", turn_id: null } },
    running: true, connection: "live", hasEarlier: false, olderStatus: "idle", goalReplies: {},
  } as ChatSnapshot;
  const store = {
    subscribe: () => () => {}, getSnapshot: () => snapshot,
    sendNow: vi.fn(async () => { throw new Error("Queue dispatch is unavailable; the message remains queued."); }),
  } as unknown as LiveStore;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  roots.push(root);
  await act(async () => { root.render(<ChatStoreProvider store={store}><QueuePanel /></ChatStoreProvider>); });
  await act(async () => {
    container.querySelector<HTMLElement>("[data-slot='web-queue-send-now']")?.click();
  });
  expect(container.querySelector('[role="alert"]')?.textContent).toContain("Queue dispatch is unavailable");
  expect(container.querySelector('[data-status="queued"]')).toBeTruthy();
});
