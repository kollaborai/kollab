import { expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";

function storeAnswering(body: unknown): LiveChatStore {
  const transport = {
    request: vi.fn(async () => new Response(JSON.stringify(body), { status: 200 })),
    streamChatEvents: vi.fn(),
  } as unknown as ChatTransport;
  return new LiveChatStore(transport, "s1");
}

it("rejects an HTTP 200 Send Now refusal with the dispatch reason, so the queued row can show it", async () => {
  const store = storeAnswering({ found: true, accepted: false, state: "queued", reason: "dispatch_unavailable" });

  await expect(store.sendNow("queued-input")).rejects.toThrow(
    "Queue dispatch is unavailable; the message remains queued.",
  );
});

it("does not reject a 200 Send Now answer for an input that already started", async () => {
  const store = storeAnswering({ id: "queued-input", state: "started", turn_id: "turn-1" });

  await expect(store.sendNow("queued-input")).resolves.toBeUndefined();
});
