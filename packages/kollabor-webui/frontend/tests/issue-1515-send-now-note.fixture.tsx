// Fixture for the browser proof of the queued Send Now note (#1515). The real Thread renders one
// held message; a Send Now the daemon refuses shows its reason under the message. Served by
// issue-1515-send-now-note-browser-acceptance.mjs; not part of the app bundle.
import { useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { Thread } from "../src/components/assistant-ui/thread";
import { MediaImageProvider } from "../src/components/media/media-view";
import type { EngineApi } from "../src/api";
import "../src/styles.css";

const REASON = "Queue dispatch is unavailable; the message remains queued.";

const input: ChatRow = {
  id: "queued-1515",
  seq: 1,
  kind: "input",
  role: "user",
  turn_id: null,
  status: "done",
  parts: [{ type: "text", text: "Please continue when cleanup finishes." }],
  created_at: "2026-11-25T00:00:00Z",
};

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
  subscribe: () => () => {},
  getSnapshot: () => snapshot,
  // The daemon refuses the admission; the input stays queued and the reason comes back.
  sendNow: async () => {
    throw new Error(REASON);
  },
  send: async () => {},
  cancel: async () => {},
  stop: async () => {},
  loadOlder: async () => {},
  retry: () => {},
  checkGoalReply: () => {},
} as unknown as LiveStore;

const api = { request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi;

function Runtime({ children }: { children: ReactNode }) {
  const current = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const repository = useMemo(() => toRepository(current.rows), [current.rows]);
  const runtime = useExternalStoreRuntime({
    messageRepository: repository,
    isRunning: current.running,
    onNew: async () => {},
    onCancel: async () => {},
  });
  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

createRoot(document.getElementById("root")!).render(
  <ChatStoreProvider store={store}>
    <MediaImageProvider api={api}>
      <Runtime>
        <main className="bg-background text-foreground h-dvh">
          <Thread commands={[]} />
        </main>
      </Runtime>
    </MediaImageProvider>
  </ChatStoreProvider>,
);
