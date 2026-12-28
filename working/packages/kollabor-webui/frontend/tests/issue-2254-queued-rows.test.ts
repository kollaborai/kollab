// A queued message shows in the queue box only. The thread shows it once a turn takes it; the daemon then
// moves its row to the end (#2254).
import { describe, expect, it } from "vitest";
import { toRepository } from "../src/chat-runtime";
import type { ChatRow, InputInfo } from "../src/chat-stream";

const row = (id: string, kind: "input" | "reply", status: string): ChatRow => ({
  id,
  seq: 1,
  kind,
  role: kind === "input" ? "user" : "assistant",
  turn_id: kind === "input" ? null : "turn-1",
  status,
  parts: [{ type: "text", text: id }],
  created_at: "2026-12-06T00:00:00Z",
});

const state = (id: string, value: InputInfo["state"]): InputInfo => ({
  id,
  state: value,
  turn_id: value === "queued" ? null : "turn-1",
});

const shown = (rows: ChatRow[], inputs: Record<string, InputInfo>, running: boolean) =>
  toRepository(rows, {}, inputs, running).messages.map((entry) => entry.message.id);

describe("thread rows for queued inputs (#2254)", () => {
  it("leaves out an input the daemon holds queued", () => {
    const rows = [row("a", "input", "done"), row("r1", "reply", "running"), row("q", "input", "queued"), row("r2", "reply", "running")];
    const inputs = { a: state("a", "started"), q: state("q", "queued") };
    expect(shown(rows, inputs, true)).toEqual(["a", "r1", "r2"]);
    expect(shown(rows, inputs, false)).toEqual(["a", "r1", "r2"]);
  });

  it("shows an input once a turn takes it", () => {
    const rows = [row("started", "input", "done"), row("joined", "input", "done")];
    const inputs = { started: state("started", "started"), joined: state("joined", "joined") };
    expect(shown(rows, inputs, true)).toEqual(["started", "joined"]);
  });

  it("leaves out a page send still on its way during a running turn, so it never flashes in the thread", () => {
    const rows = [row("r1", "reply", "running"), row("web-pending", "input", "pending")];
    expect(shown(rows, {}, true)).toEqual(["r1"]);
    expect(shown(rows, {}, false)).toEqual(["r1", "web-pending"]);
  });

  it("keeps a failed send in the thread during a running turn, where its retry note shows", () => {
    const rows = [row("r1", "reply", "running"), row("web-failed", "input", "failed")];
    expect(shown(rows, {}, true)).toEqual(["r1", "web-failed"]);
  });
});
