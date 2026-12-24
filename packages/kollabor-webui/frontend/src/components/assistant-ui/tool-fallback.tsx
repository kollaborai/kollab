"use client";

import { MetaballLoader } from "@/components/ui/metaball-loader";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import { InfoCircleFilled, TickCircleFilled, ArrowDownFilled, RefreshFilled, CloseCircleFilled } from "@aliimam/icons";
import {
  useScrollLock,
  useToolCallElapsed,
  type ToolApprovalOption,
  type ToolCallMessagePart,
  type ToolCallMessagePartProps,
  type ToolCallMessagePartStatus,
  type ToolCallMessagePartComponent,
} from "@assistant-ui/react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";
import { formatContent } from "@/utils/format-content";
import {
  askedForOk,
  humanizeToolName,
  normalizeHubMcpToolName,
  summarizeToolCall,
} from "@/utils/tool-summary";
import { Button } from "@/components/ui/button";
import {
  ChatStreamContentPreview,
  chatStreamArgsPreviewFromMetadata,
  chatStreamResultPreviewFromMetadata,
  chatStreamContentIdentity,
  type ChatStreamContentPreviewMarker,
} from "@/chat-stream-content";
import { isChatStreamToolOutputPreviewMarker, type ChatStreamToolOutputPreviewMarker } from "@/chat-stream";

import {
  CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE,
  engineApi,
  type EngineApi,
  type ChatStreamToolOutputChunk,
  type ChatStreamToolOutputType,
} from "@/api";

const ANIMATION_DURATION = 200;

const historyOutputApi = engineApi;

/** Full tool outputs already loaded once, keyed by sessionId + "\u0000" + reference. */
const historyOutputCache = new Map<string, unknown>();
/** Outputs can be megabytes: keep the most recently loaded few, oldest out first. */
const HISTORY_OUTPUT_CACHE_LIMIT = 20;
/** Loads in flight, so two cards showing the same output share one request. */
const pendingHistoryOutputs = new Map<string, Promise<unknown>>();

/** References whose last load failed, so a reopened card shows Retry instead of silently refetching. */
const failedHistoryOutputs = new Set<string>();

function historyOutputKey(sessionId: string, reference: string): string {
  return `${sessionId}\u0000${reference}`;
}

async function fetchHistoryOutput(
  sessionId: string,
  reference: string,
  api: Pick<EngineApi, "getHistoryOutput"> = historyOutputApi,
): Promise<unknown> {
  const key = historyOutputKey(sessionId, reference);
  if (historyOutputCache.has(key)) return historyOutputCache.get(key);
  const pending = pendingHistoryOutputs.get(key);
  if (pending) return pending;
  const load = (async () => {
    try {
      const response = await api.getHistoryOutput(sessionId, reference);
      historyOutputCache.set(key, response.content);
      if (historyOutputCache.size > HISTORY_OUTPUT_CACHE_LIMIT) {
        historyOutputCache.delete(historyOutputCache.keys().next().value as string);
      }
      failedHistoryOutputs.delete(key);
      return response.content;
    } catch (error) {
      failedHistoryOutputs.add(key);
      throw error;
    } finally {
      pendingHistoryOutputs.delete(key);
    }
  })();
  pendingHistoryOutputs.set(key, load);
  return load;
}

const chatStreamToolOutputApi = engineApi;
const chatStreamToolOutputCache = new Map<string, string>();
const CHAT_STREAM_TOOL_OUTPUT_CACHE_LIMIT = 5;
const pendingChatStreamToolOutputs = new Map<string, Promise<string>>();
const failedChatStreamToolOutputs = new Set<string>();

function chatStreamToolOutputKey(
  sessionId: string,
  rowId: string,
  toolCallId: string,
  outputRevision: string,
): string {
  return `${sessionId}\u0000${rowId}\u0000${toolCallId}\u0000${outputRevision}`;
}

function validChunk(chunk: ChatStreamToolOutputChunk): boolean {
  return Boolean(
    chunk &&
    typeof chunk.row_id === "string" &&
    typeof chunk.tool_call_id === "string" &&
    typeof chunk.output_revision === "string" &&
    Number.isSafeInteger(chunk.offset) &&
    Number.isSafeInteger(chunk.next_offset) &&
    Number.isSafeInteger(chunk.total_chars) &&
    (chunk.output_type === "text" || chunk.output_type === "json") &&
    typeof chunk.content === "string" &&
    typeof chunk.done === "boolean",
  );
}

function characterCount(value: string): number {
  return Array.from(value).length;
}

/** Fetch and join the bounded slices for one exact stream row and tool call. */
export async function fetchChatStreamToolOutput(
  sessionId: string,
  rowId: string,
  toolCallId: string,
  outputRevision: string,
  outputChars: number,
  outputType: ChatStreamToolOutputType,
  api: Pick<EngineApi, "getChatStreamToolOutput"> = chatStreamToolOutputApi,
): Promise<string> {
  const key = chatStreamToolOutputKey(sessionId, rowId, toolCallId, outputRevision);
  if (chatStreamToolOutputCache.has(key)) return chatStreamToolOutputCache.get(key)!;
  const pending = pendingChatStreamToolOutputs.get(key);
  if (pending) return pending;

  const load = (async () => {
    try {
      if (!Number.isSafeInteger(outputChars) || outputChars < 0) {
        throw new Error("Tool output preview has an invalid character count.");
      }
      if (!/^[0-9a-f]{64}$/.test(outputRevision)) {
        throw new Error("Tool output preview has an invalid revision.");
      }
      if (outputType !== "text" && outputType !== "json") {
        throw new Error("Tool output preview has an invalid output type.");
      }

      let content = "";
      let offset = 0;
      for (;;) {
        const chunk = await api.getChatStreamToolOutput(sessionId, rowId, toolCallId, outputRevision, {
          offset,
          limit: CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE,
        });
        if (
          !validChunk(chunk) ||
          chunk.row_id !== rowId ||
          chunk.tool_call_id !== toolCallId ||
          chunk.output_revision !== outputRevision ||
          chunk.offset !== offset ||
          chunk.total_chars !== outputChars ||
          chunk.output_type !== outputType
        ) {
          throw new Error("Tool output chunk does not match the requested result.");
        }

        const chunkChars = characterCount(chunk.content);
        const nextOffset = offset + chunkChars;
        const isEmptyFinalChunk =
          outputChars === 0 && offset === 0 && chunk.done && chunk.content === "";
        if (
          chunk.next_offset !== nextOffset ||
          (!isEmptyFinalChunk && chunk.next_offset <= offset) ||
          chunkChars > CHAT_STREAM_TOOL_OUTPUT_CHUNK_SIZE ||
          chunk.next_offset > outputChars ||
          chunk.done !== (chunk.next_offset === outputChars)
        ) {
          throw new Error("Tool output chunk has an invalid offset range.");
        }

        content += chunk.content;
        offset = chunk.next_offset;
        if (chunk.done) break;
      }

      if (characterCount(content) !== outputChars) {
        throw new Error("Tool output ended before all characters were received.");
      }
      chatStreamToolOutputCache.set(key, content);
      if (chatStreamToolOutputCache.size > CHAT_STREAM_TOOL_OUTPUT_CACHE_LIMIT) {
        chatStreamToolOutputCache.delete(chatStreamToolOutputCache.keys().next().value as string);
      }
      failedChatStreamToolOutputs.delete(key);
      return content;
    } catch (error) {
      failedChatStreamToolOutputs.add(key);
      throw error;
    } finally {
      pendingChatStreamToolOutputs.delete(key);
    }
  })();
  pendingChatStreamToolOutputs.set(key, load);
  return load;
}

const pressable = "active:scale-[0.98]";

export type ToolFallbackRootProps = Omit<
  React.ComponentProps<typeof Collapsible>,
  "open" | "onOpenChange"
> & {
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  defaultOpen?: boolean;
};

function ToolFallbackRoot({
  className,
  open: controlledOpen,
  onOpenChange: controlledOnOpenChange,
  defaultOpen = false,
  children,
  ...props
}: ToolFallbackRootProps) {
  const collapsibleRef = useRef<HTMLDivElement>(null);
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const lockScroll = useScrollLock(collapsibleRef, ANIMATION_DURATION);

  const isControlled = controlledOpen !== undefined;
  const isOpen = isControlled ? controlledOpen : uncontrolledOpen;

  const handleOpenChange = useCallback(
    (open: boolean) => {
      lockScroll();
      if (!isControlled) {
        setUncontrolledOpen(open);
      }
      controlledOnOpenChange?.(open);
    },
    [lockScroll, isControlled, controlledOnOpenChange],
  );

  return (
    <Collapsible
      ref={collapsibleRef}
      data-slot="tool-fallback-root"
      open={isOpen}
      onOpenChange={handleOpenChange}
      className={cn(
        "aui-tool-fallback-root group/tool-fallback-root -mx-1.5 w-[calc(100%+0.75rem)] [[data-slot=tool-group-content]_&]:mx-0 [[data-slot=tool-group-content]_&]:w-full",
        className,
      )}
      style={
        {
          "--animation-duration": `${ANIMATION_DURATION}ms`,
        } as React.CSSProperties
      }
      {...props}
    >
      {children}
    </Collapsible>
  );
}

type ToolStatus = ToolCallMessagePartStatus["type"];

const statusIconMap: Record<ToolStatus, React.ElementType> = {
  running: RefreshFilled,
  complete: TickCircleFilled,
  incomplete: CloseCircleFilled,
  "requires-action": InfoCircleFilled,
};

/** A running call under a second reads "<1s" instead of flickering through ms. */
export const formatToolDuration = (ms: number, running = false) => {
  if (ms < 1000) return running ? "<1s" : `${Math.round(ms)}ms`;
  const seconds = ms / 1000;
  if (seconds < 10) return `${(Math.floor(seconds * 10) / 10).toFixed(1)}s`;
  if (seconds < 60) return `${Math.floor(seconds)}s`;
  return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
};

function ToolFallbackDuration({
  running,
  className,
  ...props
}: React.ComponentProps<"span"> & { running: boolean }) {
  const elapsedMs = useToolCallElapsed();
  if (elapsedMs === undefined) return null;

  return (
    <span
      data-slot="tool-fallback-duration"
      className={cn(
        "aui-tool-fallback-duration text-muted-foreground text-xs tabular-nums",
        className,
      )}
      {...props}
    >
      {formatToolDuration(elapsedMs, running)}
    </span>
  );
}

/** A reloaded failure is the tool message's text, which opens with "Error: " or "[tool_name] ERROR: ". */
const stripErrorPrefix = (text: string) => text.replace(/^\s*(?:(?:\[\w[\w-]*\]|error:)\s*)+/i, "");

const asRecord = (value: unknown): Record<string, unknown> | undefined =>
  value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : undefined;

const harnessCard = (result: unknown) =>
  asRecord(asRecord(asRecord(result)?.metadata)?.acp);

const harnessStatusLabels: Record<string, string> = {
  pending: "Pending",
  in_progress: "Running",
  completed: "Completed",
  failed: "Failed",
};

/**
 * First line of a failed call's error. A live result is `{error, output, ...}`;
 * a reloaded one is the tool message's text.
 */
export const toolErrorLine = (result: unknown): string => {
  const record = asRecord(result);
  const card = harnessCard(result);
  const content = Array.isArray(card?.content) ? card.content : [];
  const textBlock = content.find((value) =>
    typeof asRecord(asRecord(value)?.content)?.text === "string",
  );
  const raw = typeof result === "string" ? result :
    record?.error || asRecord(asRecord(textBlock)?.content)?.text || record?.output;
  const text = typeof raw === "string" ? stripErrorPrefix(raw).trim() : "";
  return text.split(/\r?\n/, 1)[0] || "Tool call failed";
};

function ToolFallbackTrigger({
  toolName,
  argsText,
  status,
  isError,
  errorLine,
  asked,
  displayTitle,
  detail,
  className,
  ...props
}: React.ComponentProps<typeof CollapsibleTrigger> & {
  toolName: string;
  argsText?: string;
  status?: ToolCallMessagePartStatus;
  /** The call finished with an error result: red icon plus `errorLine`. */
  isError?: boolean;
  errorLine?: string;
  /** Not run: the agent asked for the user's OK in its reply instead. */
  asked?: boolean;
  displayTitle?: string;
  detail?: string;
}) {
  const statusType = status?.type ?? "complete";
  const isRunning = statusType === "running";
  const isCancelled =
    status?.type === "incomplete" && status.reason === "cancelled";
  const isFailed = isError === true && statusType === "complete" && !asked;

  const Icon = asked ? InfoCircleFilled : isFailed ? CloseCircleFilled : statusIconMap[statusType];
  const label = isCancelled && !displayTitle ? "Cancelled: " : "";
  const summary = displayTitle ?? summarizeToolCall(toolName, argsText);

  return (
    <CollapsibleTrigger
      data-slot="tool-fallback-trigger"
      className={cn(
        "aui-tool-fallback-trigger group/trigger text-muted-foreground hover:text-foreground hover:bg-muted/50 flex w-full min-w-0 max-w-full origin-left items-start gap-2 overflow-hidden rounded-md px-1.5 py-1 text-xs transition-[color,background-color,scale] active:scale-[0.99] pointer-coarse:min-h-11 pointer-coarse:py-2.5",
        className,
      )}
      {...props}
    >
      {isRunning ? (
        <MetaballLoader
          size={14}
          data-slot="tool-fallback-trigger-icon"
          className="mt-[0.1875rem] shrink-0"
          aria-hidden="true"
        />
      ) : (
        <Icon
          data-slot="tool-fallback-trigger-icon"
          aria-hidden="true"
          className={cn(
            "aui-tool-fallback-trigger-icon mt-[0.1875rem] size-3.5 shrink-0",
            isCancelled ? "text-muted-foreground/60" : isFailed ? "text-destructive" : "text-muted-foreground/75",
          )}
        />
      )}
      <span
        data-slot="tool-fallback-trigger-label"
        className={cn(
          "aui-tool-fallback-trigger-label-wrapper relative min-w-0 flex-1 overflow-hidden text-start leading-5",
          isCancelled && "text-muted-foreground line-through",
        )}
      >
        <span className="block truncate">
          {label}
          <span className="font-medium text-foreground/90">{summary}</span>
        </span>
        {detail && (
          <span data-slot="tool-fallback-trigger-status" className="block truncate text-[0.7rem]" title={detail}>
            {detail}
          </span>
        )}
        {asked && (
          <span data-slot="tool-fallback-trigger-asked" className="block truncate text-[0.7rem]">
            Asked for your OK
          </span>
        )}
        {isFailed && (
          <span
            data-slot="tool-fallback-trigger-error"
            className="text-destructive block truncate text-[0.7rem]"
          >
            {errorLine}
          </span>
        )}
        {isRunning && (
          <span
            aria-hidden
            data-slot="tool-fallback-trigger-shimmer"
            className="aui-tool-fallback-trigger-shimmer shimmer pointer-events-none absolute inset-0 truncate motion-reduce:animate-none"
          >
            {label}
            <span className="font-medium">{summary}</span>
          </span>
        )}
      </span>
      <ToolFallbackDuration running={isRunning} className="leading-5" />
      <ArrowDownFilled
        data-slot="tool-fallback-trigger-chevron"
        aria-hidden="true"
        className={cn(
          "aui-tool-fallback-trigger-chevron mt-1 size-3 shrink-0 opacity-50 transition-[transform,opacity] duration-(--animation-duration) ease-[cubic-bezier(0.32,0.72,0,1)] group-hover/trigger:opacity-100 motion-reduce:transition-none",
          "-rotate-90",
          "group-data-open/trigger:rotate-0",
          "group-data-panel-open/trigger:rotate-0",
        )}
      />
    </CollapsibleTrigger>
  );
}

function ToolFallbackContent({
  className,
  children,
  ...props
}: React.ComponentProps<typeof CollapsibleContent>) {
  return (
    <CollapsibleContent
      data-slot="tool-fallback-content"
      className={cn(
        "aui-tool-fallback-content relative overflow-hidden text-sm outline-none",
        "group/collapsible-content ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:animate-none",
        "data-closed:animate-collapsible-up",
        "data-open:animate-collapsible-down",
        "data-closed:fill-mode-forwards",
        "data-closed:pointer-events-none",
        "data-open:duration-(--animation-duration)",
        "data-closed:duration-(--animation-duration)",
        className,
      )}
      {...props}
    >
      <div
        className={cn(
          "flex flex-col gap-2 ps-7 pe-1.5 pt-1 pb-2 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:animate-none",
          "group-data-open/collapsible-content:animate-in group-data-open/collapsible-content:fade-in-0 group-data-open/collapsible-content:blur-in-[2px] group-data-open/collapsible-content:slide-in-from-top-1",
          "group-data-closed/collapsible-content:animate-out group-data-closed/collapsible-content:fade-out-0 group-data-closed/collapsible-content:blur-out-[2px] group-data-closed/collapsible-content:slide-out-to-top-1",
          "group-data-closed/collapsible-content:duration-(--animation-duration) group-data-open/collapsible-content:duration-(--animation-duration)",
        )}
      >
        {children}
      </div>
    </CollapsibleContent>
  );
}

function ToolFallbackArgs({
  argsText,
  preview,
  className,
  ...props
}: React.ComponentProps<"div"> & {
  argsText?: string;
  preview?: ChatStreamContentPreviewMarker;
}) {
  if (preview) {
    return (
      <div
        data-slot="tool-fallback-args"
        className={cn("aui-tool-fallback-args", className)}
        {...props}
      >
        <ChatStreamContentPreview key={chatStreamContentIdentity(preview)} marker={preview}>
          {(content) => (
            <pre className="aui-tool-fallback-args-value bg-muted/50 text-foreground/90 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
              {formatContent(content)}
            </pre>
          )}
        </ChatStreamContentPreview>
      </div>
    );
  }
  if (!argsText) return null;

  return (
    <div
      data-slot="tool-fallback-args"
      className={cn("aui-tool-fallback-args", className)}
      {...props}
    >
      <pre className="aui-tool-fallback-args-value bg-muted/50 text-foreground/90 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
        {formatContent(argsText)}
      </pre>
    </div>
  );
}

function HistoryOutputResult({
  sessionId,
  reference,
  preview,
}: {
  sessionId: string;
  reference: string;
  preview: unknown;
}) {
  const cacheKey = historyOutputKey(sessionId, reference);
  const [content, setContent] = useState<unknown>(() => historyOutputCache.get(cacheKey));
  const [loaded, setLoaded] = useState(() => historyOutputCache.has(cacheKey));
  const [error, setError] = useState<string | null>(() =>
    failedHistoryOutputs.has(cacheKey)
      ? "Full tool output could not be loaded. Check the connection and retry."
      : null,
  );
  const [loading, setLoading] = useState(false);
  const requestedRef = useRef(false);

  const load = useCallback(async () => {
    if (loading) return;
    setLoading(true);
    setError(null);
    try {
      const full = await fetchHistoryOutput(sessionId, reference);
      setContent(full);
      setLoaded(true);
    } catch {
      setError("Full tool output could not be loaded. Check the connection and retry.");
    } finally {
      setLoading(false);
    }
  }, [loading, reference, sessionId]);

  // The card content mounts only while the card is open, so expanding the
  // card is what loads the full output; a cached or failed load is not refetched silently.
  useEffect(() => {
    if (loaded || error || requestedRef.current) return;
    requestedRef.current = true;
    void load();
  }, [error, load, loaded]);

  return (
    <div data-slot="history-output-preview" className="mt-1 space-y-2">
      <p className="aui-tool-fallback-result-header text-muted-foreground text-xs font-medium">
        {loaded ? "Output:" : "Output preview:"}
      </p>
      <pre className="bg-muted/50 text-foreground/90 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
        {formatContent(loaded ? content : preview)}
      </pre>
      {!loaded && loading ? (
        <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
          <MetaballLoader size={14} aria-hidden="true" />
          Loading full output…
        </p>
      ) : null}
      {!loaded && error ? (
        <div className="flex flex-wrap items-center gap-2">
          <span role="alert" className="text-destructive text-xs">{error}</span>
          <Button type="button" size="sm" variant="outline" onClick={() => void load()}>
            Retry
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function ChatStreamToolOutputResult({
  sessionId,
  rowId,
  toolCallId,
  outputRevision,
  outputChars,
  outputType,
  preview,
  isError,
  asked,
}: {
  sessionId: string;
  rowId: string;
  toolCallId: string;
  outputRevision: string;
  outputChars: number;
  outputType: ChatStreamToolOutputType;
  preview: string;
  isError?: boolean;
  asked?: boolean;
}) {
  const cacheKey = chatStreamToolOutputKey(sessionId, rowId, toolCallId, outputRevision);
  const [content, setContent] = useState<string | undefined>(() => chatStreamToolOutputCache.get(cacheKey));
  const [loaded, setLoaded] = useState(() => chatStreamToolOutputCache.has(cacheKey));
  const [error, setError] = useState<string | null>(() =>
    failedChatStreamToolOutputs.has(cacheKey)
      ? "Full tool output could not be loaded. Check the connection and retry."
      : null,
  );
  const [loading, setLoading] = useState(false);
  const requestedRef = useRef(false);

  const load = useCallback(async () => {
    if (loading) return;
    setLoading(true);
    setError(null);
    try {
      const full = await fetchChatStreamToolOutput(
        sessionId,
        rowId,
        toolCallId,
        outputRevision,
        outputChars,
        outputType,
      );
      setContent(full);
      setLoaded(true);
    } catch {
      setError("Full tool output could not be loaded. Check the connection and retry.");
    } finally {
      setLoading(false);
    }
  }, [loading, outputChars, outputRevision, outputType, rowId, sessionId, toolCallId]);

  // This component mounts inside the collapsible content, so a request begins
  // only after the tool card is expanded.
  useEffect(() => {
    if (loaded || error || requestedRef.current) return;
    requestedRef.current = true;
    void load();
  }, [error, load, loaded]);

  const rawContent = loaded ? content ?? "" : preview;
  const displayedContent = isError && outputType === "text"
    ? stripErrorPrefix(rawContent)
    : rawContent;

  return (
    <div data-slot="chat-stream-tool-output-preview" className="mt-1 space-y-2">
      <p className={cn(
        "aui-tool-fallback-result-header text-xs font-medium",
        isError && !asked ? "text-destructive" : "text-muted-foreground",
      )}>
        {asked ? "Not Run:" : isError ? "Error:" : loaded ? "Output:" : "Output preview:"}
      </p>
      <pre className="bg-muted/50 text-foreground/90 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
        {formatContent(displayedContent)}
      </pre>
      {!loaded && loading ? (
        <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
          <MetaballLoader size={14} aria-hidden="true" />
          Loading full output…
        </p>
      ) : null}
      {!loaded && error ? (
        <div className="flex flex-wrap items-center gap-2">
          <span role="alert" className="text-destructive text-xs">{error}</span>
          <Button type="button" size="sm" variant="outline" onClick={() => void load()}>
            Retry
          </Button>
        </div>
      ) : null}
    </div>
  );
}


function ToolFallbackResult({
  result,
  resultPreview,
  isError,
  asked,
  className,
  ...props
}: React.ComponentProps<"div"> & {
  result?: unknown;
  resultPreview?: ChatStreamToolOutputPreviewMarker;
  isError?: boolean;
  asked?: boolean;
}) {
  if (isChatStreamToolOutputPreviewMarker(resultPreview)) {
    return (
      <div data-slot="tool-fallback-result" className={cn("aui-tool-fallback-result", className)} {...props}>
        <ChatStreamToolOutputResult
          key={resultPreview.output_revision}
          sessionId={resultPreview.session_id}
          rowId={resultPreview.row_id}
          toolCallId={resultPreview.tool_call_id}
          outputRevision={resultPreview.output_revision}
          outputChars={resultPreview.output_chars}
          outputType={resultPreview.output_type}
          preview={resultPreview.preview}
          isError={isError}
          asked={asked}
        />
      </div>
    );
  }
  const text = isError && typeof result === "string" ? stripErrorPrefix(result) : result;
  // Nothing came back: no box. A failed call's red line already says it failed.
  if (text === undefined || text === "") return null;

  const historyOutput = asRecord(result);
  if (
    historyOutput?.kind === "history-output-preview" &&
    typeof historyOutput.sessionId === "string" &&
    typeof historyOutput.reference === "string"
  ) {
    return (
      <div data-slot="tool-fallback-result" className={cn("aui-tool-fallback-result", className)} {...props}>
        <HistoryOutputResult
          sessionId={historyOutput.sessionId}
          reference={historyOutput.reference}
          preview={historyOutput.preview}
        />
      </div>
      );
  }
  const card = harnessCard(result);
  // Typed card content can include a diff beside rawOutput. Keep that richer
  // representation intact instead of flattening the result envelope to JSON.
  const content = Array.isArray(card?.content) ? card.content : [];
  const output = card?.rawOutput ?? asRecord(result)?.output;
  if (card && !content.length && (output === undefined || output === null || output === "")) return null;

  const diffOnlyCard = Boolean(
    card &&
      !isError &&
      !asked &&
      content.length > 0 &&
      content.every((value) => asRecord(value)?.type === "diff"),
  );

  return (
    <div
      data-slot="tool-fallback-result"
      className={cn("aui-tool-fallback-result", className)}
      {...props}
    >
      {diffOnlyCard ? null : (
        <p
          className={cn(
            "aui-tool-fallback-result-header text-xs font-medium",
            isError && !asked ? "text-destructive" : "text-muted-foreground",
          )}
        >
          {asked ? "Not Run:" : isError ? "Error:" : card ? "Output:" : "Result:"}
        </p>
      )}
      {card && content.length > 0 ? content.map((value, index) => {
        const block = asRecord(value);
        const nested = asRecord(block?.content);
        if (block?.type === "content" && nested?.type === "text" && typeof nested.text === "string") {
          return (
            <pre key={index} className="bg-muted/50 text-foreground/90 mt-1 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
              {nested.text}
            </pre>
          );
        }
        if (block?.type === "diff" && typeof block.newText === "string") {
          return (
            <div key={index} data-slot="tool-fallback-diff" className="mt-1 min-w-0 max-w-full space-y-1.5">
              {typeof block.path === "string" && (
                <p className="text-muted-foreground truncate font-mono text-[0.7rem]" title={block.path}>{block.path}</p>
              )}
              <div className="overflow-hidden rounded-md">
                {typeof block.oldText === "string" && (
                  <div className="bg-destructive/12 px-2.5 py-2">
                    <p className="text-destructive mb-1 text-[0.6875rem] font-medium">Before</p>
                    <pre className="text-foreground/90 max-w-full text-xs whitespace-pre-wrap wrap-anywhere">{block.oldText}</pre>
                  </div>
                )}
                <div className="bg-highlight/12 px-2.5 py-2">
                  <p className="text-highlight mb-1 text-[0.6875rem] font-medium">After</p>
                  <pre className="text-foreground/90 max-w-full text-xs whitespace-pre-wrap wrap-anywhere">{block.newText}</pre>
                </div>
              </div>
            </div>
          );
        }
        return (
          <pre key={index} className="bg-muted/50 text-foreground/90 mt-1 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">{formatContent(value)}</pre>
        );
      }) : <pre className="aui-tool-fallback-result-content bg-muted/50 text-foreground/90 mt-1 max-w-full rounded-md p-2.5 text-xs whitespace-pre-wrap wrap-anywhere">
        {formatContent(card ? output : text)}
      </pre>}
    </div>
  );
}

function ToolFallbackError({
  status,
  className,
  ...props
}: React.ComponentProps<"div"> & {
  status?: ToolCallMessagePartStatus;
}) {
  if (status?.type !== "incomplete") return null;

  const error = status.error;
  const errorText = error
    ? typeof error === "string"
      ? error
      : JSON.stringify(error)
    : null;

  if (!errorText) return null;

  const isCancelled = status.reason === "cancelled";
  const headerText = isCancelled ? "Reason cancelled:" : "Error:";

  return (
    <div
      data-slot="tool-fallback-error"
      className={cn("aui-tool-fallback-error", className)}
      {...props}
    >
      <p className="aui-tool-fallback-error-header text-muted-foreground font-semibold">
        {headerText}
      </p>
      <p className="aui-tool-fallback-error-reason text-muted-foreground">
        {errorText}
      </p>
    </div>
  );
}

const APPROVED_RESULT = "Approved by user";
const DENIED_RESULT = "User denied tool execution";

const APPROVAL_OPTION_DEFAULT_LABELS: Record<string, string> = {
  "allow-once": "Allow",
  "allow-always": "Always allow",
  "reject-once": "Deny",
  "reject-always": "Always deny",
};

const isAllowKind = (kind: string) =>
  kind === "allow-once" || kind === "allow-always";

const approvalOptionLabel = (option: ToolApprovalOption) =>
  option.label ??
  (Object.hasOwn(APPROVAL_OPTION_DEFAULT_LABELS, option.kind)
    ? APPROVAL_OPTION_DEFAULT_LABELS[option.kind]
    : undefined) ??
  option.id;

function ToolFallbackApproval({
  className,
  addResult,
  resume,
  interrupt,
  approval,
  respondToApproval,
  ...props
}: React.ComponentProps<"div"> &
  Partial<
    Pick<ToolCallMessagePartProps, "addResult" | "resume" | "respondToApproval">
  > & {
    interrupt?: ToolCallMessagePart["interrupt"];
    approval?: ToolCallMessagePart["approval"];
  }) {
  const [submitted, setSubmitted] = useState(false);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  if (
    approval != null &&
    (approval.approved !== undefined || approval.resolution !== undefined)
  )
    return null;

  // Custom (`_`-prefixed) kinds cannot be resolved to a boolean by the kit;
  // hosts using custom kinds render their own bar. A declared option list is
  // a host constraint: the kit never adds an approval path beyond it, but
  // always preserves a refusal path.
  const declaredOptions = respondToApproval ? approval?.options : undefined;
  const options = declaredOptions?.filter((o) =>
    Object.hasOwn(APPROVAL_OPTION_DEFAULT_LABELS, o.kind),
  );

  const respond = (approved: boolean) => {
    if (submitted) return;
    if (
      approval != null &&
      approval.approved === undefined &&
      respondToApproval
    ) {
      respondToApproval({ approved });
    } else if (interrupt) {
      resume?.({ approved });
    } else {
      addResult?.(approved ? APPROVED_RESULT : DENIED_RESULT);
    }
    setSubmitted(true);
  };

  const respondWithOption = (option: ToolApprovalOption) => {
    if (submitted) return;
    respondToApproval?.({ optionId: option.id });
    setSubmitted(true);
    setConfirmingId(null);
  };

  const handleOption = (option: ToolApprovalOption) => {
    if (option.confirm) {
      setConfirmingId(option.id);
    } else {
      respondWithOption(option);
    }
  };

  const confirming =
    confirmingId != null
      ? options?.find((o) => o.id === confirmingId)
      : undefined;

  if (confirming) {
    const confirmMeta =
      typeof confirming.confirm === "object" ? confirming.confirm : undefined;
    const confirmDescription =
      confirmMeta?.description ?? confirming.description;
    return (
      <div
        data-slot="tool-fallback-approval-confirm"
        className={cn(
          "aui-tool-fallback-approval-confirm flex flex-col gap-2 pt-1",
          className,
        )}
        {...props}
      >
        <p className="aui-tool-fallback-approval-confirm-title font-semibold">
          {confirmMeta?.title ?? `${approvalOptionLabel(confirming)}?`}
        </p>
        {confirmDescription && (
          <p className="aui-tool-fallback-approval-confirm-description text-muted-foreground">
            {confirmDescription}
          </p>
        )}
        {confirming.grants && confirming.grants.length > 0 && (
          <ul className="aui-tool-fallback-approval-confirm-grants flex flex-col gap-1">
            {confirming.grants.map((grant) => (
              <li key={grant}>
                <code className="aui-tool-fallback-approval-confirm-grant bg-muted rounded px-1.5 py-0.5 text-xs">
                  {grant}
                </code>
              </li>
            ))}
          </ul>
        )}
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            className={pressable}
            onClick={() => respondWithOption(confirming)}
            disabled={submitted}
          >
            Confirm
          </Button>
          <Button
            size="sm"
            variant="outline"
            className={pressable}
            onClick={() => setConfirmingId(null)}
            disabled={submitted}
          >
            Back
          </Button>
        </div>
      </div>
    );
  }

  if (declaredOptions && declaredOptions.length > 0) {
    const allowOptions = options?.filter((o) => isAllowKind(o.kind)) ?? [];
    const rejectOptions = options?.filter((o) => !isAllowKind(o.kind)) ?? [];
    return (
      <div
        data-slot="tool-fallback-approval"
        className={cn(
          "aui-tool-fallback-approval flex flex-wrap items-center gap-2 pt-1",
          className,
        )}
        {...props}
      >
        {[...allowOptions, ...rejectOptions].map((option) => (
          <Button
            key={option.id}
            size="sm"
            variant={option === allowOptions[0] ? "default" : "outline"}
            className={cn(pressable, "h-auto min-h-8 max-w-full py-2 text-left whitespace-normal wrap-anywhere")}
            onClick={() => handleOption(option)}
            disabled={submitted}
          >
            {approvalOptionLabel(option)}
          </Button>
        ))}
        {rejectOptions.length === 0 && (
          <Button
            size="sm"
            variant="outline"
            className={pressable}
            onClick={() => respond(false)}
            disabled={submitted}
          >
            Deny
          </Button>
        )}
      </div>
    );
  }

  return (
    <div
      data-slot="tool-fallback-approval"
      className={cn(
        "aui-tool-fallback-approval flex items-center gap-2 pt-1",
        className,
      )}
      {...props}
    >
      <Button
        size="sm"
        className={pressable}
        onClick={() => respond(true)}
        disabled={submitted}
      >
        Allow
      </Button>
      <Button
        size="sm"
        variant="outline"
        className={pressable}
        onClick={() => respond(false)}
        disabled={submitted}
      >
        Deny
      </Button>
    </div>
  );
}

const ToolFallbackImpl: ToolCallMessagePartComponent = ({
  toolCallId,
  toolName,
  args,
  argsText,
  providerMetadata,
  result,
  isError,
  status,
  addResult,
  resume,
  interrupt,
  approval,
  respondToApproval,
}) => {
  const argsPreview = chatStreamArgsPreviewFromMetadata(providerMetadata);
  const candidateResultPreview = chatStreamResultPreviewFromMetadata(providerMetadata);
  const resultPreview = candidateResultPreview?.tool_call_id === toolCallId
    ? candidateResultPreview
    : undefined;
  const card = harnessCard(result);
  const cardTitle =
    typeof card?.title === "string" && card.title.trim() ? card.title.trim() : undefined;
  const normalizedToolName = normalizeHubMcpToolName(cardTitle ?? toolName).replaceAll(
    "-",
    "_",
  );
  const isHubTool = ["hub_msg", "hub_reply", "hub_broadcast"].includes(
    normalizedToolName,
  );
  const rawKind = typeof card?.kind === "string" ? card.kind : undefined;
  const kind = rawKind ? humanizeToolName(rawKind) : undefined;
  const displayKind = isHubTool && rawKind?.trim().toLowerCase() === "other"
    ? undefined
    : kind;
  const cardStatus = typeof card?.status === "string" ? card.status : undefined;
  const unfinished = cardStatus === "pending" || cardStatus === "in_progress";
  const parentEnded = status?.type === "complete" || status?.type === "incomplete";
  // A pending card is the last observed state, not live activity after its
  // parent ends. Keep its payload without fabricating tool success/failure.
  const displayStatus: ToolCallMessagePartStatus | undefined =
    status?.type === "incomplete" ? status :
      cardStatus === "completed" || cardStatus === "failed" ? { type: "complete" } :
        unfinished && parentEnded ? { type: "incomplete", reason: "other" } :
          unfinished ? { type: "running" } : status;
  const displayTitle = card
    ? cardTitle
      ? isHubTool
        ? humanizeToolName(cardTitle)
        : cardTitle
      : displayKind || (toolName ? summarizeToolCall(toolName, argsText) : "Tool")
    : undefined;
  const lastStatus = cardStatus ? harnessStatusLabels[cardStatus] : undefined;
  const turnEnded = status?.type === "incomplete" && status.reason === "cancelled"
    ? "Turn cancelled" : "Turn ended";
  let routeDetail = "";
  try {
    const parsed = argsText ? JSON.parse(argsText) as Record<string, unknown> : {};
    if (isHubTool) {
      const recipient = [parsed.to, parsed.target, parsed.recipient, parsed.agent].find(
        (value): value is string => typeof value === "string" && value.trim() !== "",
      );
      routeDetail = recipient ? `To ${recipient.trim()}` : "";
    } else {
      const replyTo = parsed.reply_to ?? parsed.replyTo;
      const threadId = parsed.thread_id ?? parsed.thread;
      routeDetail = [
        threadId ? `Thread ${String(threadId)}` : "",
        replyTo ? `Replied-to ${String(replyTo)}` : "",
      ].filter(Boolean).join(" · ");
    }
  } catch { /* malformed tool args remain presentation-only */ }
  const detail = [displayKind, routeDetail, unfinished && parentEnded
    ? `${turnEnded} · Last reported: ${lastStatus}` : lastStatus].filter(Boolean).join(" · ");
  const isCancelled =
    status?.type === "incomplete" && status.reason === "cancelled";
  // A gated tool row has no approval data of its own: the engine asks through a
  // separate `request_permission` card (PermissionTool.tsx), and a second
  // Allow/Deny bar here would send an answer the engine rejects.
  const needsApproval =
    status?.type === "requires-action" &&
    (approval != null || interrupt != null);
  const hasResult = result !== undefined || resultPreview !== undefined;
  const failed = (isError === true || cardStatus === "failed") && hasResult;
  const errorLine = failed
    ? toolErrorLine(resultPreview?.preview ?? result)
    : undefined;
  const asked = askedForOk(errorLine);

  const [open, setOpen] = useState(needsApproval);
  const [prevNeedsApproval, setPrevNeedsApproval] = useState(needsApproval);
  if (needsApproval !== prevNeedsApproval) {
    setPrevNeedsApproval(needsApproval);
    if (needsApproval) setOpen(true);
  }

  return (
    <ToolFallbackRoot open={open} onOpenChange={setOpen}>
      <ToolFallbackTrigger
        toolName={toolName}
        argsText={argsText}
        status={displayStatus}
        isError={failed}
        errorLine={errorLine}
        asked={asked}
        displayTitle={displayTitle}
        detail={detail || undefined}
        title={displayTitle}
      />
      <ToolFallbackContent>
        <ToolFallbackError status={status} />
        {/* A harness diff already shows the edit as Before/After; its raw args repeat it. */}
        {!(Array.isArray(card?.content) && card.content.some((block) => asRecord(block)?.type === "diff")) && (
          <ToolFallbackArgs
            argsText={argsPreview ? undefined : argsText}
            preview={argsPreview}
            className={cn(isCancelled && "opacity-60")}
          />
        )}
        {needsApproval && (
          <ToolFallbackApproval
            addResult={addResult}
            resume={resume}
            interrupt={interrupt}
            approval={approval}
            respondToApproval={respondToApproval}
          />
        )}
        {(!isCancelled || card) && <ToolFallbackResult result={result} resultPreview={resultPreview} isError={failed} asked={asked} />}
      </ToolFallbackContent>
    </ToolFallbackRoot>
  );
};

const ToolFallback = memo(
  ToolFallbackImpl,
) as unknown as ToolCallMessagePartComponent & {
  Root: typeof ToolFallbackRoot;
  Trigger: typeof ToolFallbackTrigger;
  Content: typeof ToolFallbackContent;
  Args: typeof ToolFallbackArgs;
  Result: typeof ToolFallbackResult;
  Error: typeof ToolFallbackError;
  Approval: typeof ToolFallbackApproval;
};

ToolFallback.displayName = "ToolFallback";
ToolFallback.Root = ToolFallbackRoot;
ToolFallback.Trigger = ToolFallbackTrigger;
ToolFallback.Content = ToolFallbackContent;
ToolFallback.Args = ToolFallbackArgs;
ToolFallback.Result = ToolFallbackResult;
ToolFallback.Error = ToolFallbackError;
ToolFallback.Approval = ToolFallbackApproval;

export {
  ToolFallback,
  ToolFallbackRoot,
  ToolFallbackTrigger,
  ToolFallbackContent,
  ToolFallbackArgs,
  ToolFallbackResult,
  ToolFallbackError,
  ToolFallbackApproval,
  fetchHistoryOutput,
  historyOutputKey,
};
