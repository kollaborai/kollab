import { expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";

it("preserves a held Send Now response detail when the transport returns a response", async () => {
  const detail = "Queue dispatch is unavailable; the message remains queued.";
  const transport = {
    request: vi.fn(async () => new Response(JSON.stringify({ detail }), { status: 503 })),
    streamChatEvents: vi.fn(),
  } as unknown as ChatTransport;
  const store = new LiveChatStore(transport, "s1");

  await expect(store.sendNow("queued-input")).rejects.toThrow(detail);
});
