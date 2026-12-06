import { describe, expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";
import type { ChatRow, ChatStreamEvent } from "../src/chat-stream";
import type { ChatRowCache } from "../src/chat-row-cache";

const row: ChatRow = {
  id: "r1",
  seq: 1,
  kind: "reply",
  role: "assistant",
  turn_id: "t1",
  status: "completed",
  parts: [{ type: "text", text: "done" }],
  created_at: "2026-11-25T00:00:00Z",
};
const event = (seq: number, type: string, data: unknown): ChatStreamEvent => ({
  seq,
  conversation_uid: "conv-1",
  generation: "daemon-1",
  type,
  data,
} as ChatStreamEvent);
const snapshot = event(1, "snapshot", {
  rows: [row], next_seq: 2, older: null, turns: [], inputs: [],
});

function transport(events: ChatStreamEvent[]): ChatTransport {
  return {
    request: vi.fn(async () => new Response("{}", { status: 202 })),
    streamChatEvents: vi.fn(async (_id, _cursor, signal, onEvent, onOpen) => {
      onOpen?.();
      events.forEach((item) => onEvent?.(item));
      await new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve()));
    }),
  };
}

describe("issue 2103 chat row cache", () => {
  it("does not save rows again for input.state or turn.state events", async () => {
    const cache: ChatRowCache = { load: vi.fn(async () => null), save: vi.fn(async () => {}) };
    const store = new LiveChatStore(transport([
      snapshot,
      event(2, "input.state", { id: "web-a1", state: "started", turn_id: "t1" }),
      event(3, "turn.state", { turn_id: "t1", state: "running", input_ids: ["web-a1"] }),
    ]), "s1", { cache });
    store.start();
    await vi.waitFor(() => expect(store.running).toBe(true));
    expect(cache.save).toHaveBeenCalledTimes(1);
    store.dispose();
  });
});
