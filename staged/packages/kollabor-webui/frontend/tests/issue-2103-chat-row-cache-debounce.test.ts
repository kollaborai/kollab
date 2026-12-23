import { expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";
import type { ChatRow, ChatStreamEvent } from "../src/chat-stream";

const row = (text: string): ChatRow => ({
  id: "r1",
  seq: 1,
  kind: "reply",
  role: "assistant",
  turn_id: "t1",
  status: "completed",
  parts: [{ type: "text", text }],
  created_at: "2026-11-25T00:00:00Z",
});

const event = (seq: number, type: string, data: unknown) => ({
  seq,
  conversation_uid: "conv-1",
  generation: "daemon-1",
  type,
  data,
}) as ChatStreamEvent;

it("coalesces changed settled-row upserts within the cache debounce window", async () => {
  vi.useFakeTimers();
  let emit: ((event: ChatStreamEvent) => void) | undefined;
  const cache = { load: vi.fn(async () => null), save: vi.fn(async () => {}) };
  const transport: ChatTransport = {
    request: vi.fn(async () => new Response("{}", { status: 202 })),
    streamChatEvents: vi.fn(async (_id, _cursor, signal, onEvent, onOpen) => {
      emit = onEvent;
      onOpen?.();
      await new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve(), { once: true }));
    }),
  };
  const store = new LiveChatStore(transport, "s1", { cache });

  try {
    store.start();
    expect(store.connection).toBe("live");
    emit?.(event(1, "snapshot", { rows: [], next_seq: 2, older: null, turns: [], inputs: [] }));
    await vi.advanceTimersByTimeAsync(100);
    expect(cache.save).toHaveBeenCalledTimes(1);

    cache.save.mockClear();
    emit?.(event(2, "row.upsert", row("first")));
    await vi.advanceTimersByTimeAsync(50);
    emit?.(event(3, "row.upsert", row("second")));

    expect(cache.save).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(99);
    expect(cache.save).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);

    expect(cache.save).toHaveBeenCalledTimes(1);
    expect(cache.save).toHaveBeenCalledWith("s1", [row("second")]);
  } finally {
    store.dispose();
    vi.useRealTimers();
  }
});
