// The assistant-ui runtime over the chat store (#1451). The store owns the rows,
// the running state and the paging; assistant-ui mirrors the rows through a
// message repository, deletes included. Spec: docs/specs/webui-chat-single-stream.md.
// Shapes: ./chat-stream.ts. The store: ./chat-store.ts.

import { useMemo, useSyncExternalStore } from "react";
import {
  ExportedMessageRepository,
  useExternalStoreRuntime,
  type AppendMessage,
  type AssistantRuntime,
  type ExternalStoreAdapter,
  type TextMessagePart,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import type { ReadonlyJSONObject } from "assistant-stream/utils";
import {
  CHAT_STREAM_PERMISSION_PROMPT_PREVIEW_KIND,
  isChatStreamToolOutputPreviewMarker,
  isRoomInput,
  isRoomInvitation,
  newInputId,
  type ChatPart,
  type ChatRow,
  type ChatStore,
  type InputInfo,
  type TurnInfo,
} from "./chat-stream";
import { imageAttachmentAdapter } from "./image-attachment";
import type { ChatSnapshot, LiveStore } from "./chat-store";
import { isWaitingRow } from "./queue-state";

/** The client prefix for the input ids the web UI picks: newInputId(WEB_INPUT_PREFIX). */
export const WEB_INPUT_PREFIX = "web";

type LikePart = Exclude<ThreadMessageLike["content"], string>[number];
const EMPTY_RECOVERABLE_PREVIEW_TEXT = "\u200b";

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const isTextPart = (part: { readonly type: string }): part is TextMessagePart => part.type === "text";

/** What a call of the speak tool says out loud (#3506), named as Kollab, Claude Code or Codex name it. "" when nobody hears it. */
function spokenLine(part: Extract<ChatPart, { type: "tool-call" }>): string {
  if (part.is_error || !/^(?:mcp\.kollab-hub\.|mcp__kollab-hub__)?speak$/.test(part.tool_name)) return "";
  const args = isRecord(part.args) ? part.args : {};
  const { text } = isRecord(args.arguments) ? args.arguments : args; // Codex wraps the arguments
  return typeof text === "string" ? text.trim() : "";
}

const partCache = new WeakMap<ChatPart, LikePart>();
const rowCache = new WeakMap<ChatRow, { running: boolean; message: ThreadMessageLike }>();

function toPart(part: ChatPart): LikePart {
  const cached = partCache.get(part);
  if (cached) return cached;
  const converted = convertPart(part);
  partCache.set(part, converted);
  return converted;
}

function convertPart(part: ChatPart): LikePart {
  switch (part.type) {
    case "text": {
      const hasPreview = Boolean(part.chat_stream_content_preview || part.chat_stream_part_preview);
      const text = hasPreview && part.text.trim() === ""
        ? EMPTY_RECOVERABLE_PREVIEW_TEXT
        : part.text;
      return {
        type: "text",
        text,
        ...(hasPreview
          ? { providerMetadata: { kollab: {
              ...(text !== part.text ? { chat_stream_text: part.text } : {}),
              ...(part.chat_stream_content_preview ? { chat_stream_content_preview: part.chat_stream_content_preview } : {}),
              ...(part.chat_stream_part_preview ? { chat_stream_part_preview: part.chat_stream_part_preview } : {}),
            } } }
          : {}),
      };
    }
    case "reasoning": {
      const hasPreview = Boolean(part.chat_stream_content_preview);
      const text = hasPreview && part.text.trim() === ""
        ? EMPTY_RECOVERABLE_PREVIEW_TEXT
        : part.text;
      return {
        type: "reasoning",
        text,
        ...(hasPreview
          ? { providerMetadata: { kollab: {
              ...(text !== part.text ? { chat_stream_text: part.text } : {}),
              ...(part.chat_stream_content_preview
                ? { chat_stream_content_preview: part.chat_stream_content_preview }
                : {}),
            } } }
          : {}),
      };
    }
    case "tool-call": {
      const said = spokenLine(part);
      if (said) return { type: "text", text: said };
      const resultPreview = isChatStreamToolOutputPreviewMarker(part.chat_stream_result_preview) &&
          part.chat_stream_result_preview.tool_call_id === part.tool_call_id
        ? part.chat_stream_result_preview
        : undefined;
      return {
        type: "tool-call",
        toolCallId: part.tool_call_id,
        toolName: part.tool_name,
        args: isRecord(part.args) ? (part.args as ReadonlyJSONObject) : {},
        argsText: JSON.stringify(part.args ?? {}),
        // assistant-ui treats a tool call without a result as unfinished.
        // A valid external result marker is the stored result's replacement.
        result: part.result !== undefined ? part.result : resultPreview ? null : undefined,
        isError: part.is_error ?? undefined,
        ...(part.chat_stream_args_preview || resultPreview
          ? { providerMetadata: { kollab: {
              ...(part.chat_stream_args_preview ? { chat_stream_args_preview: part.chat_stream_args_preview } : {}),
              ...(resultPreview ? { chat_stream_result_preview: resultPreview } : {}),
            } } }
          : {}),
      };
    }
    case "image":
      return { type: "image", image: part.url };
    case "prompt":
      return {
        type: "data-prompt",
        id: part.prompt_id,
        data: part.chat_stream_part_preview
          ? { kind: CHAT_STREAM_PERMISSION_PROMPT_PREVIEW_KIND, marker: part.chat_stream_part_preview }
          : part.data,
      };
    case "hub-note":
      // The thread draws hub notes from the store row; assistant-ui only needs a valid part.
      return { type: "data-hub-note", data: part };
  }
}

/** One stored row as the message assistant-ui renders. */
export function toThreadMessageLike(row: ChatRow, turns: Readonly<Record<string, TurnInfo>> = {}): ThreadMessageLike {
  const running = row.role === "assistant" && (row.status === "running" || row.status === "streaming") && row.turn_id !== null && turns[row.turn_id]?.state === "running";
  const cached = rowCache.get(row);
  if (cached && cached.running === running) return cached.message;
  // assistant-ui's ThreadSystemMessage only accepts a single text part. Keep
  // structured system rows renderable by storing them as assistant messages and
  // routing them back through the system renderer using chatRowRole metadata.
  const hasStructuredSystemParts = row.role === "system" && row.parts.some((part) => part.type !== "text");
  const message: ThreadMessageLike = {
    id: row.id,
    role: hasStructuredSystemParts ? "assistant" : row.role,
    createdAt: new Date(row.created_at),
    content: row.parts.map(toPart),
    metadata: { custom: {
      chatRowKind: row.kind,
      chatRowStatus: row.status,
      // A row this page added for a send (seq -1) is not on the stream yet; every other row is one the daemon has.
      chatRowLocal: row.seq < 0,
      chatTurnId: row.turn_id,
      chatRowRole: row.role,
      ...(row.media ? { media: row.media } : {}),
      ...(row.chat_stream_parts_preview ? { chatStreamPartsPreview: row.chat_stream_parts_preview } : {}),
    } },
    // Failed replies carry their explanation in the row text. Marking these
    // messages incomplete makes assistant-ui add a second generic error box.
    ...(running ? { status: { type: "running" as const } } : {}),
  };
  rowCache.set(row, { running, message });
  return message;
}

/** A grouped run's status: running while any tool runs, else failed if any failed, else the newest. */
function groupStatus(prev: ChatRow["status"], next: ChatRow["status"]): ChatRow["status"] {
  for (const active of ["running", "streaming"] as const) {
    if (prev === active || next === active) return active;
  }
  return prev === "failed" ? prev : next;
}

/** Whether `next` continues `prev`'s run of tool calls: both tool rows of one turn, with no parts preview. */
function continuesToolRun(prev: ChatRow, next: ChatRow): boolean {
  return prev.kind === "tool" && next.kind === "tool" && prev.role === "assistant" && next.role === "assistant" &&
    prev.turn_id !== null && prev.turn_id === next.turn_id &&
    !prev.chat_stream_parts_preview && !next.chat_stream_parts_preview;
}

/**
 * The repository for the rows, in row order. The daemon stores each tool call as its own row; a turn's
 * consecutive tool rows become one message (under the first row's id) so the thread groups them as one
 * set of steps. Every other row is its own message.
 *
 * A queued input shows in the queue box, not the thread (#2254). When a turn takes it the daemon moves
 * its row to the end, and the thread shows it there. A page send made during a running turn waits for
 * its stream row the same way, so it does not flash in the thread before the queue box lists it.
 */
export function toRepository(
  rows: readonly ChatRow[],
  turns: Readonly<Record<string, TurnInfo>> = {},
  inputs: Readonly<Record<string, InputInfo>> = {},
  running = false,
): ExportedMessageRepository {
  const merged: ChatRow[] = [];
  for (const row of rows) {
    if (row.kind === "input" && isRoomInvitation(row.id)) continue;
    const sources = row.turn_id ? turns[row.turn_id]?.input_ids : undefined;
    if (sources?.length === 1 && isRoomInput(sources[0])) {
      // The public post has its own row. Keep private answers and unrelated tools.
      if (row.kind === "tool" && row.parts.every((p) => p.type === "tool-call" &&
        /^(?:mcp\.kollab-hub\.|mcp__kollab-hub__)?room_reply$/.test(p.tool_name))) continue;
      if (row.kind === "reply" && row.parts.every(isTextPart) &&
        row.parts.map((part) => part.text).join("").trim() === ".") continue;
    }
    // No parts at all: the agent chose to stay quiet, the words were not for it (#3506). A reply that the
    // model left empty has a blank text part, and says so (#2745).
    if (row.kind === "reply" && row.parts.length === 0 && !row.chat_stream_parts_preview) continue;
    // Removed from the queue before any turn took it: the daemon keeps the record, the chat drops it.
    if (row.kind === "input" && row.status === "cancelled" && row.turn_id === null) continue;
    if (isWaitingRow(row, inputs) || (running && row.kind === "input" && row.status === "pending")) continue;
    const prev = merged.at(-1);
    if (prev && continuesToolRun(prev, row)) {
      merged[merged.length - 1] = {
        ...prev,
        parts: [...prev.parts, ...row.parts],
        status: groupStatus(prev.status, row.status),
      };
    } else {
      merged.push(row);
    }
  }
  return ExportedMessageRepository.fromArray(merged.map((row) => toThreadMessageLike(row, turns)));
}

/** The text of a composed message: its text parts joined in order, other parts ignored. */
export function messageText(message: AppendMessage): string {
  const parts: readonly { readonly type: string }[] = message.content;
  return parts
    .filter(isTextPart)
    .map((part) => part.text)
    .join("");
}

/**
 * The adapter for assistant-ui. A send goes out as one input under a web id, with
 * the text untrimmed; blank text sends nothing. Stop cancels the turn.
 *
 * The message type stays the default, ThreadMessage: the repository already holds
 * converted messages. ExternalStoreAdapter<ThreadMessageLike> would require a convertMessage.
 */
export function buildAdapter(
  store: Pick<ChatStore, "send" | "stop" | "loadOlder">,
  flags: { running: boolean; hasEarlier: boolean },
  repository: ExportedMessageRepository,
): ExternalStoreAdapter {
  return {
    messageRepository: repository,
    isRunning: flags.running,
    hasEarlier: flags.hasEarlier,
    onLoadEarlier: () => store.loadOlder(),
    onCancel: () => store.stop(),
    adapters: { attachments: imageAttachmentAdapter },
    onNew: async (message) => {
      const text = messageText(message);
      if (text.trim() === "") return;
      await store.send({ id: newInputId(WEB_INPUT_PREFIX), text });
    },
  };
}

/** The assistant-ui runtime for the store: the thread shows its rows and follows its running state. */
export function useChatRuntime(store: LiveStore): AssistantRuntime {
  const snap: ChatSnapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  // Turn transitions can change message status without changing the rows.
  const repository = useMemo(
    () => toRepository(snap.rows, snap.turns, snap.inputs, snap.running),
    [snap.rows, snap.turns, snap.inputs, snap.running],
  );
  return useExternalStoreRuntime(
    buildAdapter(store, { running: snap.running, hasEarlier: snap.hasEarlier }, repository),
  );
}
