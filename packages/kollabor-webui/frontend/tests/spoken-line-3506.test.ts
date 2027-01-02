// #3506: what the agent says out loud with its speak tool reads as its reply in the chat, not as a closed tool row.
import { describe, expect, it } from "vitest";
import { toRepository } from "../src/chat-runtime";
import type { ChatPart, ChatRow } from "../src/chat-stream";

const call = (tool_name: string, args: unknown, more: Partial<Extract<ChatPart, { type: "tool-call" }>> = {}): ChatPart =>
  ({ type: "tool-call", tool_call_id: `call-${tool_name}`, tool_name, args, result: "Said.", ...more });
const row = (id: string, ...parts: ChatPart[]): ChatRow => ({
  id, seq: 1, kind: "tool", role: "assistant", turn_id: "turn", status: "done", parts, created_at: "2026-12-25T00:00:00Z",
});
const shown = (...rows: ChatRow[]) => toRepository(rows).messages.flatMap(({ message }) => message.content);

describe("a spoken line in the chat (#3506)", () => {
  it.each([
    ["Kollab's own agent", "speak", { text: "Two files." }],
    ["Claude Code", "mcp__kollab-hub__speak", { text: "Two files.", quiet: true }],
    ["Codex", "mcp.kollab-hub.speak", { server: "kollab-hub", tool: "speak", arguments: { text: "Two files." } }],
  ])("%s: the words are a reply", (_agent, name, args) => {
    expect(shown(row("a", call(name, args)))).toMatchObject([{ type: "text", text: "Two files." }]);
  });

  it("stands between the steps around it", () => {
    const parts = shown(row("a", call("terminal", { command: "ls" })), row("b", call("speak", { text: "On it." })), row("c", call("terminal", { command: "pwd" })));
    expect(parts.map((part) => part.type)).toEqual(["tool-call", "text", "tool-call"]);
  });

  it.each([
    ["a line nobody heard", call("speak", { text: "Hello." }, { is_error: true, result: "Voice mode is off." })],
    ["a call without words yet", call("speak", {}, { result: undefined })],
    ["another server's tool of that name", call("mcp__radio__speak", { text: "Hello." })],
  ])("%s stays a tool row", (_what, part) => {
    expect(shown(row("a", part))).toMatchObject([{ type: "tool-call" }]);
  });
});

describe("a reply that stays quiet (#3506)", () => {
  const reply = (id: string, ...parts: ChatPart[]): ChatRow => ({ ...row(id, ...parts), kind: "reply", status: "completed" });

  it("has no message: the line was not for the agent", () => {
    expect(toRepository([reply("quiet"), reply("next", { type: "text", text: "Yes." })]).messages.map(({ message }) => message.id)).toEqual(["next"]);
  });

  it("is not the same as a reply that the model left empty", () => {
    expect(toRepository([reply("empty", { type: "text", text: "" })]).messages).toHaveLength(1);
  });
});
