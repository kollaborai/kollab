import { expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";
import type { ChatRow, ChatStreamEvent } from "../src/chat-stream";

const row: ChatRow = {
  id: "r1", seq: 1, kind: "reply", role: "assistant", turn_id: "t1", status: "completed",
  parts: [{ type: "text", text: "done" }], created_at: "2026-11-25T00:00:00Z",
};
const event = (seq: number, type: string, data: unknown) => ({
  seq, conversation_uid: "conv-1", generation: "daemon-1", type, data,
}) as ChatStreamEvent;
const snapshot = event(1, "snapshot", { rows: [row], next_seq: 2, older: null, turns: [], inputs: [] });

it("skips cache serialization when an upsert repeats unchanged settled rows", async () => {
  const transport: ChatTransport = {
    request: vi.fn(async () => new Response("{}", { status: 202 })),
    streamChatEvents: vi.fn(async (_id, _cursor, signal, onEvent, onOpen) => {
      onOpen?.();
      onEvent?.(snapshot);
      onEvent?.(event(2, "row.upsert", { ...row, parts: [...row.parts] }));
      await new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve()));
    }),
  };
  const stringify = vi.spyOn(JSON, "stringify");
  const store = new LiveChatStore(transport, "s1", { cache: { load: vi.fn(async () => null), save: vi.fn(async () => {}) } });
  store.start();
  await vi.waitFor(() => expect(store.connection).toBe("live"));
  expect(stringify).toHaveBeenCalledTimes(1);
  stringify.mockRestore();
  store.dispose();
});
