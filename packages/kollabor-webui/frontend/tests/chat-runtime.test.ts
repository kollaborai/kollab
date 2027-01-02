// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { fromThreadMessageLike, toMessagePartStatus } from "@assistant-ui/core/internal";
import fixture from "./fixtures/chat-stream/bad-gap.json";
import { applyChatStreamEvent, initialStreamState } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import {
  chatStreamStreamingText,
  chatStreamTextFromMetadata,
  messageHasRecoverableChatStreamPreview,
} from "../src/chat-stream-content";
import {
  WEB_INPUT_PREFIX,
  buildAdapter,
  messageText,
  toRepository,
  toThreadMessageLike,
} from "../src/chat-runtime";
import { ToolFallback } from "../src/components/assistant-ui/tool-fallback";

const WHEN = "2026-11-25T10:00:00.000Z";

type Flags = Parameters<typeof buildAdapter>[1];
type Store = Parameters<typeof buildAdapter>[0];
type Append = Parameters<typeof messageText>[0];

function row(id: string, parts: ChatRow["parts"], role: ChatRow["role"] = "assistant"): ChatRow {
  return { id, seq: 1, kind: "reply", role, turn_id: null, status: "complete", parts, created_at: WHEN };
}

/** The content of an AppendMessage; the adapter reads nothing else from it. */
function appendOf(content: unknown[]): Append {
  return { content } as unknown as Append;
}

/** An adapter over a fake store whose methods are mocks. */
function adapterFor(flags: Flags) {
  const store = { send: vi.fn(), stop: vi.fn(), loadOlder: vi.fn() };
  const adapter = buildAdapter(store as unknown as Store, flags, toRepository([]));
  return { store, adapter };
}

describe("WEB_INPUT_PREFIX", () => {
  it("is 'web'", () => {
    expect(WEB_INPUT_PREFIX).toBe("web");
  });
});

describe("toThreadMessageLike", () => {
  it("keeps the row id and role, and builds createdAt from created_at", () => {
    const message = toThreadMessageLike(row("row-1", [], "user"));
    expect(message.id).toBe("row-1");
    expect(message.role).toBe("user");
    expect(message.createdAt).toEqual(new Date(WHEN));
  });

  it("carries the authoritative stream turn id in custom metadata", () => {
    const message = toThreadMessageLike({ ...row("reply-1", [], "assistant"), turn_id: "turn-1" });
    expect(message.metadata?.custom).toEqual({
      chatRowKind: "reply",
      chatRowStatus: "complete",
      chatRowLocal: false,
      chatTurnId: "turn-1",
      chatRowRole: "assistant",
    });
  });

  it("maps text and reasoning parts to parts of the same type", () => {
    const message = toThreadMessageLike(
      row("row-2", [
        { type: "reasoning", text: "checking the file" },
        { type: "text", text: "Done." },
      ]),
    );
    expect(message.content).toEqual([
      { type: "reasoning", text: "checking the file" },
      { type: "text", text: "Done." },
    ]);
  });

  it("preserves the full-text retrieval marker beside a bounded text part", () => {
    const marker = {
      kind: "chat-stream-content-preview",
      session_id: "session-1",
      row_id: "row-2",
      part_index: 0,
      field: "text",
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "text",
      output_revision: "a".repeat(64),
      preview: "visible prefix",
    };
    const part = {
      type: "text" as const,
      text: "visible prefix",
      chat_stream_content_preview: marker,
    } as unknown as ChatRow["parts"][number];

    const message = toThreadMessageLike(row("row-2", [part]));

    expect(message.content[0]).toMatchObject({
      type: "text",
      text: "visible prefix",
      providerMetadata: { kollab: { chat_stream_content_preview: marker } },
    });
  });

  it("preserves the full-text retrieval marker beside a bounded reasoning part", () => {
    const marker = {
      kind: "chat-stream-content-preview",
      session_id: "session-1",
      row_id: "row-reasoning",
      part_index: 0,
      field: "reasoning",
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "text",
      output_revision: "c".repeat(64),
      preview: "reasoning prefix",
    };
    const part = {
      type: "reasoning" as const,
      text: "reasoning prefix",
      chat_stream_content_preview: marker,
    } as unknown as ChatRow["parts"][number];

    const message = toThreadMessageLike(row("row-reasoning", [part]));

    expect(message.content[0]).toMatchObject({
      type: "reasoning",
      text: "reasoning prefix",
      providerMetadata: { kollab: { chat_stream_content_preview: marker } },
    });
  });

  it("keeps blank text and reasoning previews recoverable through assistant-ui conversion", () => {
    const textMarker = {
      kind: "chat-stream-content-preview" as const,
      session_id: "session-blank",
      row_id: "row-blank-text",
      part_index: 0,
      field: "text" as const,
      output_bytes: 12_000,
      output_chars: 12_000,
      output_type: "text" as const,
      output_revision: "d".repeat(64),
      preview: " \n\t ",
    };
    const reasoningMarker = {
      ...textMarker,
      row_id: "row-blank-reasoning",
      field: "reasoning" as const,
      output_revision: "e".repeat(64),
    };
    const textMessage = toThreadMessageLike(row("row-blank-text", [{
      type: "text",
      text: textMarker.preview,
      chat_stream_content_preview: textMarker,
    } as unknown as ChatRow["parts"][number]]));
    const reasoningMessage = toThreadMessageLike(row("row-blank-reasoning", [{
      type: "reasoning",
      text: reasoningMarker.preview,
      chat_stream_content_preview: reasoningMarker,
    } as unknown as ChatRow["parts"][number]]));

    const text = fromThreadMessageLike(textMessage, "fallback-text", { type: "complete" });
    const reasoning = fromThreadMessageLike(reasoningMessage, "fallback-reasoning", { type: "complete" });

    expect(text.content).toHaveLength(1);
    expect(text.content[0]).toMatchObject({
      type: "text",
      providerMetadata: { kollab: { chat_stream_text: textMarker.preview } },
    });
    const textPart = text.content[0];
    expect(textPart.type).toBe("text");
    if (textPart.type === "text") {
      const streamedText = chatStreamTextFromMetadata(textPart.providerMetadata, textPart.text);
      expect(streamedText).toBe(textMarker.preview);
      expect(chatStreamStreamingText(textMarker, `${streamedText}continued`, "full recovered text"))
        .toBe("full recovered textcontinued");
    }
    expect(reasoning.content).toHaveLength(1);
    expect(reasoning.content[0]).toMatchObject({
      type: "reasoning",
      providerMetadata: { kollab: { chat_stream_text: reasoningMarker.preview } },
    });
  });

  it("passes the dedicated args marker through provider metadata without inspecting args", () => {
    const marker = {
      kind: "chat-stream-content-preview" as const,
      session_id: "session-args",
      row_id: "row-args",
      part_index: 0,
      field: "args" as const,
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "json" as const,
      output_revision: "b".repeat(64),
      preview: '{"bounded":true}',
    };
    const markerShapedUserArgs = {
      kind: "chat-stream-content-preview",
      field: "args",
      application_value: "user supplied data",
    };
    const message = toThreadMessageLike(row("row-args", [{
      type: "tool-call",
      tool_call_id: "call-large",
      tool_name: "inspect",
      args: {},
      chat_stream_args_preview: marker,
    }]));
    const toolPart = message.content[0];
    expect(toolPart).toMatchObject({
      type: "tool-call",
      args: {},
      providerMetadata: { kollab: { chat_stream_args_preview: marker } },
    });
    expect(messageHasRecoverableChatStreamPreview(undefined, [toolPart])).toBe(true);

    const opaqueMessage = toThreadMessageLike(row("row-opaque", [{
      type: "tool-call",
      tool_call_id: "call-opaque",
      tool_name: "inspect",
      args: markerShapedUserArgs,
    }]));
    expect(opaqueMessage.content[0]).toMatchObject({ type: "tool-call" });
    expect(opaqueMessage.content[0]).not.toHaveProperty("providerMetadata");
    expect(opaqueMessage.content[0]).toMatchObject({
      argsText: JSON.stringify(markerShapedUserArgs),
    });
    expect(messageHasRecoverableChatStreamPreview(undefined, [opaqueMessage.content[0]])).toBe(false);
  });

  it("passes the dedicated tool result marker through provider metadata", () => {
    const marker = {
      kind: "chat-stream-tool-output-preview" as const,
      session_id: "session-result",
      row_id: "row-result",
      tool_call_id: "call-result",
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "text" as const,
      output_revision: "f".repeat(64),
      preview: "bounded result",
    };
    const message = toThreadMessageLike(row("row-result", [{
      type: "tool-call",
      tool_call_id: "call-result",
      tool_name: "inspect",
      args: {},
      chat_stream_result_preview: marker,
    } as unknown as ChatRow["parts"][number]]));

    expect(message.content[0]).toMatchObject({
      type: "tool-call",
      result: null,
      providerMetadata: { kollab: { chat_stream_result_preview: marker } },
    });
    expect(messageHasRecoverableChatStreamPreview(undefined, [message.content[0]])).toBe(true);
  });

  it("keeps marker-shaped ordinary tool results opaque", () => {
    const result = {
      kind: "chat-stream-tool-output-preview",
      preview: "user supplied value",
    };
    const message = toThreadMessageLike(row("row-opaque-result", [{
      type: "tool-call",
      tool_call_id: "call-opaque-result",
      tool_name: "inspect",
      args: {},
      result,
    }]));

    expect(message.content[0]).toMatchObject({ result });
    expect(message.content[0]).not.toHaveProperty("providerMetadata");
  });

  it("carries a row-parts page marker in message metadata and part recovery in provider metadata", () => {
    const partsPreview = {
      kind: "chat-stream-parts-preview",
      session_id: "session-1",
      row_id: "row-large",
      part_count: 120,
      output_bytes: 500_000,
      output_chars: 420_000,
      output_type: "json" as const,
      output_revision: "d".repeat(64),
    };
    const partPreview = {
      kind: "chat-stream-part-preview",
      session_id: "session-1",
      row_id: "row-large",
      part_index: 0,
      output_bytes: 50_000,
      output_chars: 30_000,
      output_type: "json" as const,
      output_revision: "e".repeat(64),
      preview: "[Large part. Expand to load full content.]",
    };
    const largeRow = {
      ...row("row-large", [{
        type: "text" as const,
        text: partPreview.preview,
        chat_stream_part_preview: partPreview,
      }]),
      chat_stream_parts_preview: partsPreview,
    } as unknown as ChatRow;

    const message = toThreadMessageLike(largeRow);

    expect(message.metadata?.custom).toMatchObject({ chatStreamPartsPreview: partsPreview });
    expect(message.content[0]).toMatchObject({
      type: "text",
      text: partPreview.preview,
      providerMetadata: { kollab: { chat_stream_part_preview: partPreview } },
    });
  });

  it("preserves an argument preview marker beside the tool call args", () => {
    const marker = {
      kind: "chat-stream-content-preview",
      session_id: "session-1",
      row_id: "row-3",
      part_index: 1,
      field: "args",
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "json",
      output_revision: "b".repeat(64),
      preview: '{"command":"echo..."}',
    };
    const message = toThreadMessageLike(
      row("row-3", [{
        type: "tool-call",
        tool_call_id: "call-1",
        tool_name: "terminal",
        args: {},
        chat_stream_args_preview: marker,
      }]),
    );

    expect(message.content[0]).toMatchObject({
      type: "tool-call",
      args: {},
      providerMetadata: { kollab: { chat_stream_args_preview: marker } },
    });
  });

  it("maps a tool-call part to toolCallId, toolName, args, argsText and isError", () => {
    const message = toThreadMessageLike(
      row("row-3", [
        {
          type: "tool-call",
          tool_call_id: "call-1",
          tool_name: "search",
          args: { query: "kollab" },
          result: { hits: 2 },
          is_error: false,
        },
      ]),
    );
    expect(message.content).toEqual([
      {
        type: "tool-call",
        toolCallId: "call-1",
        toolName: "search",
        args: { query: "kollab" },
        argsText: '{"query":"kollab"}',
        result: { hits: 2 },
        isError: false,
      },
    ]);
  });

  it("normalizes a null tool error flag to undefined", () => {
    const message = toThreadMessageLike(
      row("nullable", [{ type: "tool-call", tool_call_id: "c", tool_name: "test", args: {}, is_error: null }]),
    );
    expect((message.content as { isError?: boolean }[])[0].isError).toBeUndefined();
  });

  it("preserves a failed local input status in custom metadata", () => {
    const message = toThreadMessageLike({
      ...row("send-failed", [{ type: "text", text: "keep this draft" }], "user"),
      status: "failed",
    });
    expect(message.metadata?.custom).toEqual({
      chatRowKind: "reply",
      chatRowStatus: "failed",
      chatRowLocal: false,
      chatTurnId: null,
      chatRowRole: "user",
    });
  });

  it("keeps structured system rows renderable as system rows", () => {
    const promptRow: ChatRow = {
      ...row("prompt-row", [{ type: "prompt", prompt_id: "permission-1", data: { command: "pytest" } }], "system"),
      kind: "prompt",
      status: "open",
    };
    const message = toThreadMessageLike(promptRow);

    expect(message.role).toBe("assistant");
    expect(message.content).toEqual([
      { type: "data-prompt", id: "permission-1", data: { command: "pytest" } },
    ]);
    expect(message.metadata?.custom).toMatchObject({ chatRowRole: "system", chatRowKind: "prompt" });
  });

  it("gives empty args when the tool-call args are not a plain object", () => {
    const message = toThreadMessageLike(
      row("row-4", [{ type: "tool-call", tool_call_id: "call-2", tool_name: "list", args: ["a"] }]),
    );
    expect(message.content).toEqual([
      { type: "tool-call", toolCallId: "call-2", toolName: "list", args: {}, argsText: '["a"]' },
    ]);
  });

  it("maps an image part to { type: 'image', image: url }", () => {
    const message = toThreadMessageLike(row("row-5", [{ type: "image", url: "data:image/png;base64,AAAA" }]));
    expect(message.content).toEqual([{ type: "image", image: "data:image/png;base64,AAAA" }]);
  });

  it("maps a prompt part to a data-prompt part carrying id and data", () => {
    const data = { question: "Proceed?", options: ["yes", "no"] };
    const message = toThreadMessageLike(row("row-6", [{ type: "prompt", prompt_id: "p-1", data }]));
    expect(message.content).toEqual([{ type: "data-prompt", id: "p-1", data }]);
  });

  it("wraps clipped permission prompt data with its dedicated recovery marker", () => {
    const marker = {
      kind: "chat-stream-part-preview" as const,
      session_id: "session-prompt",
      row_id: "row-prompt",
      part_index: 0,
      output_bytes: 40_000,
      output_chars: 40_000,
      output_type: "json" as const,
      output_revision: "e".repeat(64),
      preview: "bounded permission details",
    };
    const message = toThreadMessageLike(row("row-prompt", [{
      type: "prompt",
      prompt_id: "p-1",
      data: { tool_id: "tool-1", command: "clipped" },
      chat_stream_part_preview: marker,
    } as unknown as ChatRow["parts"][number]]));

    expect(message.content[0]).toEqual({
      type: "data-prompt",
      id: "p-1",
      data: { kind: "kollab-chat-stream-permission-prompt-preview", marker },
    });
  });
});

describe("toRepository", () => {
  it("a grouped tool message stays running while any of its tools runs (#1451 review)", () => {
    const tool = (id: string, status: string) => ({
      ...row(id, [{ type: "tool-call" as const, tool_call_id: `call-${id}`, tool_name: "read_file", args: {} }]),
      kind: "tool" as const,
      turn_id: "t1",
      status,
    }) as ChatRow;
    const running = { t1: { turn_id: "t1", state: "running" as const, input_ids: [] } };
    const statusOf = (rows: ChatRow[]) => toRepository(rows, running).messages[0].message.status.type;
    expect(statusOf([tool("a", "failed"), tool("b", "running")])).toBe("running");
    expect(statusOf([tool("a", "running"), tool("b", "complete")])).toBe("running");
    // A failed tool shows its own error mark; only a failed reply marks the message as an error.
    expect(statusOf([tool("a", "complete"), tool("b", "failed")])).not.toBe("incomplete");
  });

  it("leaves out a message removed from the queue before any turn took it (#1451)", () => {
    const input = (id: string, status: string, turn: string | null) =>
      ({ ...row(id, [{ type: "text" as const, text: id }], "user"), kind: "input" as const, status, turn_id: turn }) as ChatRow;
    const ids = toRepository([
      input("removed", "cancelled", null),
      input("cut-off", "cancelled", "t1"),
      input("sent", "completed", "t2"),
    ]).messages.map((m) => m.message.id);
    expect(ids).toEqual(["cut-off", "sent"]);
  });

  it("keeps the failed reply explanation in its row without a generic error state", () => {
    const explanation = "The engine could not finish this turn.";
    const failedReply = { ...row("reply-x", [{ type: "text" as const, text: explanation }]), status: "failed" } as ChatRow;
    const message = toRepository([failedReply]).messages[0].message;
    expect(message.content).toEqual([{ type: "text", text: explanation }]);
    expect(message.status.type).toBe("complete");
  });

  it("puts a turn's consecutive tool rows in one message so the thread groups them (#1451)", () => {
    const tool = (id: string, turn: string | null) => ({
      ...row(id, [{ type: "tool-call" as const, tool_call_id: `call-${id}`, tool_name: "read_file", args: {} }]),
      kind: "tool" as const,
      turn_id: turn,
    }) as ChatRow;
    const reply = { ...row("reply-1", [{ type: "text" as const, text: "checking" }]), turn_id: "t1" } as ChatRow;
    const rows = [reply, tool("a", "t1"), tool("b", "t1"), tool("c", "t1"), tool("d", "t2")];
    const messages = toRepository(rows).messages.map((m) => m.message);

    expect(messages.map((m) => m.id)).toEqual(["reply-1", "a", "d"]);
    expect(messages[1].content.map((part) => part.type === "tool-call" ? part.toolCallId : part.type))
      .toEqual(["call-a", "call-b", "call-c"]);
  });

  it("treats an externalized result as complete through assistant-ui and keeps failures visible", () => {
    const resultPreview = {
      kind: "chat-stream-tool-output-preview" as const,
      session_id: "session-result",
      row_id: "row-failed-result",
      tool_call_id: "call-failed-result",
      output_bytes: 80_000,
      output_chars: 80_000,
      output_type: "text" as const,
      output_revision: "f".repeat(64),
      preview: "Error: permission denied\nmore details",
    };
    const failedRow = {
      ...row("row-failed-result", [{
        type: "tool-call" as const,
        tool_call_id: resultPreview.tool_call_id,
        tool_name: "read_file",
        args: {},
        chat_stream_result_preview: resultPreview,
        is_error: true,
      }]),
      status: "failed",
    } as ChatRow;
    const message = toRepository([failedRow]).messages[0].message;
    const part = message.content[0];
    const status = toMessagePartStatus(message, 0, part);

    expect(part).toMatchObject({ result: null, isError: true });
    expect(status).toEqual({ type: "complete" });
    const markup = renderToStaticMarkup(createElement(ToolFallback, {
      type: "tool-call",
      toolCallId: "call-failed-result",
      toolName: "read_file",
      args: {},
      argsText: "{}",
      result: part.type === "tool-call" ? part.result : undefined,
      isError: part.type === "tool-call" ? part.isError : undefined,
      providerMetadata: part.type === "tool-call" ? part.providerMetadata : undefined,
      status,
      addResult: async () => undefined,
      resume: () => undefined,
      respondToApproval: async () => undefined,
    }));
    expect(markup).toContain('data-slot="tool-fallback-trigger-error"');
    expect(markup).toContain("permission denied");
  });

  it("tracks running assistant rows through turn end without marking completed rows active", () => {
    const active = { ...row("active", [
      { type: "reasoning" as const, text: "thinking" },
      { type: "tool-call" as const, tool_call_id: "c", tool_name: "test", args: {} },
    ]), turn_id: "t1", status: "running" };
    const completed = { ...row("done", [{ type: "text" as const, text: "Done." }]), turn_id: "t1", status: "complete" };
    const running = { t1: { turn_id: "t1", state: "running" as const, input_ids: [] } };
    const ended = { t1: { ...running.t1, state: "ended" as const } };
    expect(toRepository([completed, active], running).messages.map((m) => m.message.status.type)).toEqual(["complete", "running"]);
    expect(toRepository([active], ended).messages[0].message.status.type).not.toBe("running");
  });

  it("replays a contract streaming row through its turn lifecycle", () => {
    const [snapshot, streaming] = fixture.events;
    const turn = { turn_id: "t1", state: "running", input_ids: [] };
    let state = initialStreamState;
    for (const event of [snapshot, streaming, { seq: 3, conversation_uid: "conv-1", generation: "fixture-daemon-1", type: "turn.state", data: turn }]) {
      const result = applyChatStreamEvent(state, event);
      expect(result.outcome.kind).toBe("applied");
      state = result.state;
    }
    expect(toRepository(state.rows, state.turns).messages[0].message.status.type).toBe("running");
    const ended = applyChatStreamEvent(state, {
      seq: 4, conversation_uid: "conv-1", generation: "fixture-daemon-1", type: "turn.state", data: { ...turn, state: "ended" },
    });
    expect(ended.outcome.kind).toBe("applied");
    expect(toRepository(ended.state.rows, ended.state.turns).messages[0].message.status.type).toBe("complete");
  });

  it("returns one message per row, in row order", () => {
    const repository = toRepository(["a", "b", "c"].map((id) => row(id, [{ type: "text", text: id }])));
    expect(repository.messages.map((item) => item.message.id)).toEqual(["a", "b", "c"]);
  });
});

describe("messageText", () => {
  it("joins the text parts of an AppendMessage and ignores other parts", () => {
    const message = appendOf([
      { type: "text", text: "Look at " },
      { type: "image", image: "data:image/png;base64,AAAA" },
      { type: "text", text: "this" },
    ]);
    expect(messageText(message)).toBe("Look at this");
  });
});

describe("buildAdapter", () => {
  it("onNew sends one input whose id is web- plus 24 hex digits, with the composed text untrimmed", async () => {
    const { store, adapter } = adapterFor({ running: false, hasEarlier: false });
    await adapter.onNew(appendOf([{ type: "text", text: "  first " }, { type: "text", text: "second  " }]));
    expect(store.send).toHaveBeenCalledTimes(1);
    expect(store.send).toHaveBeenCalledWith({
      id: expect.stringMatching(/^web-[0-9a-f]{24}$/),
      text: "  first second  ",
    });
  });

  it("onNew sends nothing for whitespace-only text", async () => {
    const { store, adapter } = adapterFor({ running: false, hasEarlier: false });
    await adapter.onNew(appendOf([{ type: "text", text: " \n\t " }]));
    expect(store.send).not.toHaveBeenCalled();
  });

  it("onCancel calls store.stop and onLoadEarlier calls store.loadOlder", async () => {
    const { store, adapter } = adapterFor({ running: true, hasEarlier: true });
    await adapter.onCancel?.();
    await adapter.onLoadEarlier?.();
    expect(store.stop).toHaveBeenCalledTimes(1);
    expect(store.loadOlder).toHaveBeenCalledTimes(1);
  });

  it("passes isRunning and hasEarlier from the flags it is given", () => {
    const { adapter } = adapterFor({ running: true, hasEarlier: false });
    expect(adapter.isRunning).toBe(true);
    expect(adapter.hasEarlier).toBe(false);
  });
});

describe("hub-note parts", () => {
  it("map to a data-hub-note part, so a hub note row never carries an undefined part", () => {
    const part = { type: "hub-note" as const, from: "lapis", to: "", text: "build is green", observed: true, kind: "broadcast" };
    const like = toThreadMessageLike({
      id: "hub-1",
      seq: 3,
      kind: "note",
      role: "system",
      turn_id: null,
      status: "done",
      parts: [part],
      created_at: "2026-11-25T00:00:00Z",
    });
    expect(like.content).toEqual([{ type: "data-hub-note", data: part }]);
  });
});
