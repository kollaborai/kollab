import { AssistantRuntimeProvider, ComposerPrimitive } from "@assistant-ui/react";
import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import type { ChatStreamEvent } from "../../src/chat-stream";
import { ChatStoreProvider, LiveChatStore, type ChatTransport, useChatStore } from "../../src/chat-store";
import { useChatRuntime } from "../../src/chat-runtime";
import { WebQueuePanelMount } from "../../src/components/web-queue/WebQueuePanelMount";
import "../../src/styles.css";

declare global {
  interface Window {
    chatHarness: {
      threadMounts: number;
      publish: (type: string, data: unknown) => void;
    };
  }
}

const conversationUid = "queue-edit-proof";
const generation = "queue-edit-proof-generation";
let sequence = 0;
let receive: ((event: ChatStreamEvent) => void) | null = null;

function publish(type: string, data: unknown): void {
  sequence += 1;
  receive?.({
    seq: sequence,
    conversation_uid: conversationUid,
    generation,
    type,
    data,
  } as ChatStreamEvent);
}

const transport: ChatTransport = {
  async request(route, init) {
    const cancelled = route.match(/\/inputs\/([^/]+)\/cancel$/);
    if (init?.method === "POST" && cancelled) {
      publish("input.state", {
        id: decodeURIComponent(cancelled[1]),
        state: "ended",
        turn_id: null,
        outcome: "cancelled",
      });
    }
    return new Response("{}", { status: 200 });
  },
  async streamChatEvents(_sessionId, _cursor, signal, onEvent, onOpen) {
    if (!onEvent) throw new Error("chat stream callback is required");
    receive = onEvent;
    onOpen?.();
    onEvent({
      seq: 0,
      conversation_uid: conversationUid,
      generation,
      type: "snapshot",
      data: { rows: [], next_seq: 1, older: null, turns: [], inputs: [] },
    });
    await new Promise<void>((resolve) => {
      const close = () => resolve();
      if (signal?.aborted) close();
      else signal?.addEventListener("abort", close, { once: true });
    });
  },
};

const store = new LiveChatStore(transport, "s1", { retryBaseMs: 0 });
window.chatHarness = { threadMounts: 0, publish };

function ConnectionStatus() {
  const chat = useChatStore();
  return <div className="sr-only" id="connection">{chat.connection}</div>;
}

function Fixture() {
  const runtime = useChatRuntime(store);
  useEffect(() => {
    store.start();
    window.chatHarness.threadMounts += 1;
    return () => store.dispose();
  }, []);

  return (
    <ChatStoreProvider store={store}>
      <AssistantRuntimeProvider runtime={runtime}>
        <main className="flex min-h-dvh flex-col bg-background text-foreground">
          <div className="mx-auto flex w-full max-w-(--thread-max-width) flex-1 px-4 pt-6">
            <p className="mt-auto pb-4 text-sm text-muted-foreground">The agent is working.</p>
          </div>
          <div className="aui-thread-viewport-footer safe-bottom mx-auto flex w-full max-w-(--thread-max-width) flex-col gap-2.5 px-4 pb-4">
            <WebQueuePanelMount />
            <ComposerPrimitive.Root
              id="queue-edit-proof-composer"
              className="aui-composer-root flex min-w-0 flex-1 flex-col rounded-(--composer-radius) bg-(--composer-bg) p-(--composer-padding) shadow-[0_4px_16px_-8px_rgba(0,0,0,0.08),0_1px_2px_rgba(0,0,0,0.04)]"
            >
              <ComposerPrimitive.Input
                aria-label="Message input"
                placeholder="Message…"
                rows={1}
                className="aui-composer-input caret-primary min-h-9 min-w-0 resize-none bg-transparent px-1 py-1.5 text-base leading-6 outline-none pointer-fine:text-sm"
              />
            </ComposerPrimitive.Root>
            <ConnectionStatus />
          </div>
        </main>
      </AssistantRuntimeProvider>
    </ChatStoreProvider>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("queue edit proof root is missing");
createRoot(root).render(<Fixture />);
