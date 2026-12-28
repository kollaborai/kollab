import { useRef } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { toRepository } from "../src/chat-runtime";
import {
  applyChatStreamEvent,
  ChatStoreProvider,
  initialStreamState,
  useChatStore,
  type ChatSnapshot,
  type ChatStoreView,
  type LiveStore,
} from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import "../src/styles.css";

type Issue2104Proof = {
  appends: number;
  complete: boolean;
  repositoryConversionPasses: number;
  settledToolArgumentSerializations: number;
  stableActionCount: number;
  stableActionTotal: number;
};

declare global {
  interface Window {
    __issue2104Proof: Issue2104Proof;
  }
}

const actionNames = ["send", "sendNow", "cancel", "stop", "loadOlder", "retry", "checkGoalReply"] as const;
const actionTotal = actionNames.length;

function ConversationProof() {
  const chat = useChatStore();
  const baseline = useRef<readonly unknown[] | null>(null);
  const currentActions = actionNames.map((name) => chat[name]);
  if (baseline.current === null) baseline.current = currentActions;
  const proof = window.__issue2104Proof;
  proof.repositoryConversionPasses += 1;
  proof.stableActionCount = currentActions.filter((action, index) => action === baseline.current?.[index]).length;
  proof.stableActionTotal = actionTotal;

  const repository = toRepository(chat.rows, chat.turns, chat.inputs, chat.running);
  void repository;
  const latestPart = chat.rows.at(-1)?.parts[0];
  const latestReply = latestPart?.type === "text" ? latestPart.text : "";

  return (
    <main className="min-h-screen bg-background p-8 text-foreground">
      <section className="mx-auto max-w-3xl space-y-6">
        <header className="space-y-2">
          <h1 className="text-2xl font-semibold">Conversation streaming proof</h1>
          <p className="text-muted-foreground text-sm">
            Fifty settled tool rows remain in the thread while one reply receives 100 append events.
          </p>
        </header>
        <dl className="grid grid-cols-2 gap-x-8 gap-y-5 text-sm">
          <div>
            <dt className="text-muted-foreground">Stream appends</dt>
            <dd className="mt-1 text-lg font-semibold" data-testid="stream-appends">{proof.appends} / 100</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Repository conversion passes</dt>
            <dd className="mt-1 text-lg font-semibold" data-testid="conversion-passes">{proof.repositoryConversionPasses}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Settled tool argument serializations</dt>
            <dd className="mt-1 text-lg font-semibold" data-testid="tool-serializations">
              {proof.settledToolArgumentSerializations} / 50
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Stable chat action identities</dt>
            <dd className="mt-1 text-lg font-semibold" data-testid="stable-actions">
              {proof.stableActionCount} / {proof.stableActionTotal}
            </dd>
          </div>
        </dl>
        <section className="space-y-1" aria-live="polite">
          <h2 className="text-sm font-medium">Latest streamed reply</h2>
          <p className="text-muted-foreground text-sm" data-testid="latest-reply">
            {latestReply.length} characters received
          </p>
          <p className="text-xs text-muted-foreground" data-testid="proof-status">
            {proof.complete ? "Streaming complete" : "Streaming in progress"}
          </p>
        </section>
      </section>
    </main>
  );
}

function makeRow(id: string, seq: number, kind: ChatRow["kind"], turnId: string, parts: ChatRow["parts"]): ChatRow {
  return {
    id,
    seq,
    kind,
    role: "assistant",
    turn_id: turnId,
    status: kind === "reply" ? "streaming" : "complete",
    parts,
    created_at: "2026-01-01T00:00:00Z",
  };
}

function snapshotOf(state: typeof initialStreamState): ChatSnapshot {
  return {
    rows: state.rows,
    inputs: state.inputs,
    turns: state.turns,
    goalReplies: {},
    running: true,
    connection: "live",
    hasEarlier: false,
    olderStatus: "idle",
  };
}

function streamEvent(seq: number, type: string, data: unknown) {
  return { seq, type, data, conversation_uid: "issue-2104-proof", generation: "proof" };
}

const settledTools = Array.from({ length: 50 }, (_, index) => {
  const args = { issue2104TrackedToolArg: true, path: `/workspace/file-${index}.txt`, content: "settled file content" };
  return makeRow(`tool-${index}`, index + 1, "tool", "settled-turn", [{
    type: "tool-call",
    tool_call_id: `tool-call-${index}`,
    tool_name: "write_file",
    args,
    result: "ok",
  }]);
});
const reply = makeRow("streaming-reply", 51, "reply", "live-turn", [{ type: "text", text: "" }]);
let streamState = applyChatStreamEvent(
  initialStreamState,
  streamEvent(1, "snapshot", {
    rows: [...settledTools, reply],
    next_seq: 2,
    older: null,
    turns: [
      { turn_id: "settled-turn", state: "ended", input_ids: [] },
      { turn_id: "live-turn", state: "running", input_ids: [] },
    ],
    inputs: [],
  }),
).state;

let currentSnapshot = snapshotOf(streamState);
const listeners = new Set<() => void>();
const store = {
  getSnapshot: () => currentSnapshot,
  subscribe: (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  send: () => undefined,
  sendNow: () => undefined,
  cancel: () => undefined,
  stop: () => undefined,
  loadOlder: () => undefined,
  retry: () => undefined,
  checkGoalReply: () => undefined,
  start: () => undefined,
  dispose: () => undefined,
} as unknown as LiveStore;

function publish(next: ChatSnapshot) {
  currentSnapshot = next;
  for (const listener of listeners) listener();
}

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Issue 2104 proof root is missing.");
const root = createRoot(rootElement);
flushSync(() => root.render(<ChatStoreProvider store={store}><ConversationProof /></ChatStoreProvider>));

async function streamReply() {
  const proof = window.__issue2104Proof;
  for (let index = 0; index < 100; index += 1) {
    const result = applyChatStreamEvent(streamState, streamEvent(index + 2, "row.append", {
      id: "streaming-reply",
      part: 0,
      text: "x",
    }));
    if (result.outcome.kind !== "applied") {
      throw new Error(`Issue 2104 stream append ${index + 1} was not applied: ${JSON.stringify(result.outcome)}`);
    }
    streamState = result.state;
    proof.appends = index + 1;
    proof.complete = proof.appends === 100;
    flushSync(() => publish(snapshotOf(streamState)));
    await new Promise<void>((resolve) => window.requestAnimationFrame(() => resolve()));
  }
}

void streamReply();
