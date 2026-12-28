import { describe, expect, it } from "vitest";
import type { ChatRow } from "../src/chat-stream";
import { toThreadMessageLike } from "../src/chat-runtime";

const input = (seq: number): ChatRow => ({
  id: "input-1",
  seq,
  kind: "input",
  role: "user",
  turn_id: null,
  status: "failed",
  parts: [{ type: "text", text: "draft" }],
  created_at: "2026-12-05T00:00:00.000Z",
});

describe("chatRowLocal (#2043)", () => {
  it("marks a row the page added for a send (seq -1) as local", () => {
    expect(toThreadMessageLike(input(-1)).metadata?.custom).toMatchObject({ chatRowStatus: "failed", chatRowLocal: true });
  });

  it("does not mark a row from the stream as local", () => {
    expect(toThreadMessageLike(input(0)).metadata?.custom).toMatchObject({ chatRowLocal: false });
    expect(toThreadMessageLike(input(7)).metadata?.custom).toMatchObject({ chatRowLocal: false });
  });
});
