"use client";

import {
  ComposerAddAttachment,
  ComposerAttachments,
  UserMessageAttachments,
} from "@/components/assistant-ui/attachment";
import {
  ComposerPalette,
  type ComposerPaletteItem,
} from "@/components/assistant-ui/composer-palette";
import { commandSecondary, webPaletteCommands } from "@/components/assistant-ui/command-surface";
import {
  ChatStreamContentPreview,
  ChatStreamStreamingContent,
  chatStreamContentIdentity,
  chatStreamContentPreviewFromMetadata,
  chatStreamTextFromMetadata,
  chatStreamPartPreviewFromMetadata,
  chatStreamPartsPreviewFromCustom,
  canExportChatStreamMarkdown,
  messageHasRecoverableChatStreamPreview,
} from "@/chat-stream-content";
import { ChatStreamPartPreview, ChatStreamPartsPreview } from "@/chat-stream-parts";
import { MessageTimingBadge } from "@/components/assistant-ui/message-timing";
import {
  Reasoning,
  ReasoningContent,
  ReasoningRoot,
  ReasoningText,
  ReasoningTrigger,
} from "@/components/assistant-ui/reasoning";
import { OpenPanelContext, ProviderUnavailableNotice } from "@/components/assistant-ui/provider-unavailable";
import { ToolFallback } from "@/components/assistant-ui/tool-fallback";
import {
  ToolGroupContent,
  ToolGroupRoot,
  ToolGroupTrigger,
} from "@/components/assistant-ui/tool-group";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { MENU_CARDS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { resolveMediaSegment, splitMediaSegments } from "@/components/media/media-tokens";
import {
  MediaThumb,
  MessageImage,
  useMediaViewer,
  useSessionMedia,
} from "@/components/media/media-view";
import { agentStatus, roleNameFromBundles } from "@/components/panels/panel-model";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { cn } from "@/lib/utils";
import { beforeProviderUnavailable } from "@/provider-readiness";
import {
  loadComposerAttachments,
  loadComposerDraft,
  loadPersistedComposerAttachments,
  saveComposerAttachments,
  saveComposerDraft,
} from "@/composer-draft";
import {
  collectImageAttachments,
  orphanImageNotice,
  stripImageTokens,
  stripLeadingImageTokens,
  type StoredComposerAttachment,
} from "@/composer-restore";
import { useShallow } from "zustand/shallow";
import type { ThreadUserMessagePart } from "@assistant-ui/core";
import {
  useVoiceMode,
  type VoiceActivity,
  type VoiceMode,
} from "@/voice-mode";
import { useRoomVoiceMode, useVoiceRoomLive, VoiceRoomBar } from "@/voice/voice-room";
import { usePendingPermissionCancellation } from "@/permission-cancellation";
import { isBiometricApprovalRequiredError } from "@/phonelink/biometric";
import { PermissionResponseContext, permissionSummary, type PermissionArgs } from "@/components/PermissionTool";
import { imageAttachmentAdapter, toInputAttachments } from "@/image-attachment";
import { useChatStore, WEB_INPUT_PREFIX, type ConnectionState } from "@/chat-store";
import { useIsMobile } from "@/hooks/use-mobile";
import { isGoalText, newGoalReplyId } from "@/utils/goal-cancel";
import { threadBanner, useOlderBanner } from "@/history-banner";
import { newInputId, type ChatRow, type InputRequest } from "@/chat-stream";
import { composerAction } from "@/queue-state";
import { engineApi, type AgentBundleEntry, type AgentPoolEntry, type AgentSkill, type MediaEntry, type NetworkAgent, type SessionState, type SlashCommand } from "@/api";
import {
  matchPluginCommand,
  pluginCommandCatalogReady,
  pluginCommandConflicts,
  pluginCommandEntries,
  pluginCommandFailure,
  pluginCommandItems,
  pluginCommandSubmissionPending,
  reservedCommandKeys,
  warnPluginCommandConflicts,
  canRestorePluginCommandDraft,
} from "@/plugins/composer-commands";
import { PluginTaggedText, PluginToolPart } from "@/plugins/renderers";
import { rendererConflicts, warnRendererConflicts } from "@/plugins/renderer-select";
import { slashCatalogNotice } from "./slash-catalog-notice";
import { pluginRegistry, usePlugins } from "@/plugins/registry";
import { logPluginFailure } from "@/plugins/plugin-errors";
import {
  panelCommandRequest,
  type PanelOpenRequest,
} from "@/components/panels/panel-model";
import {
  ActionBarMorePrimitive,
  ActionBarPrimitive,
  AuiIf,
  ComposerPrimitive,
  ErrorPrimitive,
  groupPartByType,
  MessagePrimitive,
  ThreadPrimitive,
  type PendingAttachment,
  type ImageMessagePartProps,
  type ToolCallMessagePartComponent,
  useAui,
  useAuiEvent,
  useAuiState,
  TextMessagePartProvider,
} from "@assistant-ui/react";
import { ArrowCircleDownFilled, ArrowUpFilled, TickCircleFilled, CopyFilled, ImportFilled, Microphone2Filled, MoreFilled, StopCircleFilled } from "@aliimam/icons";
import {
  createContext,
  useContext,
  useEffect,
  useId,
  useMemo,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type FC,
  type KeyboardEvent,
  type PropsWithChildren,
  type ReactNode,
} from "react";

const PLUGIN_COMMAND_SUBMISSION_WAIT_MS = 2_000;
const hasPendingApproval = (rows: readonly ChatRow[]) => rows.some((row) => row.parts.some((part) => {
  if (part.type === "tool-call") return part.tool_name === "request_permission" && part.result === undefined;
  return part.type === "prompt" && row.kind === "prompt" && row.role === "system" && row.status === "open" &&
    !(typeof part.data === "object" && part.data !== null && "resolution" in part.data);
}));

type PendingPluginSubmission = {
  text: string;
  session: string | null;
  timer: number;
  sendsNow: boolean;
};

export type ThreadGroupPart = MessagePrimitive.GroupedParts.GroupPart;

type AssistantActivityPart = {
  type: string;
  status?: { type?: string };
  result?: unknown;
};

export function hasActiveActivityPart(parts: readonly AssistantActivityPart[]): boolean {
  return parts.some(
    (part) =>
      (part.type === "tool-call" &&
        (part.status?.type === "running" || part.result === undefined)) ||
      (part.type === "reasoning" && part.status?.type === "running"),
  );
}

export const AssistantActivityIndicator: FC<{ hasActiveActivityPart: boolean }> = ({
  hasActiveActivityPart,
}) => {
  if (hasActiveActivityPart) return null;
  return (
    <span
      data-slot="aui_assistant-message-indicator"
      role="status"
      className="text-muted-foreground inline-flex items-center gap-2 py-1 text-xs"
      aria-label="Assistant is working"
    >
      <MetaballLoader size={14} aria-hidden="true" />
    </span>
  );
};

/**
 * Optional component overrides for the thread. `AssistantMessage` and
 * `Welcome` replace whole sections; the remaining slots override how the
 * assistant message renders tool calls and part groups. Tool UIs registered
 * by name (toolkit `render`, `useAssistantDataUI`) take precedence over
 * `ToolFallback`.
 */
export type ThreadComponents = {
  /** Companion docked beside the input once the conversation has started. */
  ComposerLeading?: ComponentType | undefined;
  AssistantMessage?: ComponentType | undefined;
  Welcome?: ComponentType | undefined;
  /** A user message, including an input row carrying structured hub data. */
  UserMessage?: ComponentType | undefined;
  ToolFallback?: ToolCallMessagePartComponent | undefined;
  ToolGroup?:
    | ComponentType<PropsWithChildren<{ group: ThreadGroupPart }>>
    | undefined;
  ReasoningGroup?:
    | ComponentType<PropsWithChildren<{ group: ThreadGroupPart }>>
    | undefined;
  /** A system message, e.g. another agent's hub message. */
  SystemMessage?: ComponentType | undefined;
};

export type ThreadProps = {
  components?: ThreadComponents | undefined;
  agents?: readonly AgentPoolEntry[] | undefined;
  commands?: readonly SlashCommand[] | undefined;
  commandCatalogStatus?: "loading" | "ready" | "empty" | "unavailable" | "fallback" | undefined;
  onRetryCommands?: (() => void) | undefined;
  /** Open a Settings tab; called for a bare panel command typed in the composer. */
  onOpenPanel?: ((request: PanelOpenRequest) => void) | undefined;
  onOpenWelcome?: (() => void) | undefined;
  /** Offer image attachments; false hides the paperclip and refuses drops and pastes. */
  attachmentsEnabled?: boolean | undefined;
  /** Per-agent/conversation localStorage key for the unsent composer text. */
  draftKey?: string | null | undefined;
  /** Daemon-backed queue shown in the sticky composer footer. */
  queuePanel?: ReactNode | undefined;
  /** A notice drawn just above the queue, such as a ringing knock (#3037). */
  composerNotice?: ReactNode | undefined;
  /** A harness session takes no Send Now: it steers a message into its running turn. */
  harness?: boolean | undefined;
};


function composerRevisionSignature(text: string, attachments: readonly { id: string }[]): string {
  return JSON.stringify([text, attachments.map(({ id }) => id)]);
}

const EMPTY_COMPONENTS: ThreadComponents = {};

// The send per draft key that has not been answered yet. Outlives a thread, so
// a chat reopened mid-send keeps its box empty and gets the draft if it fails.
type SendingDraft = {
  text: string;
  attachments: Parameters<typeof collectImageAttachments>[0];
  retry: { fingerprint: string; input: InputRequest } | null;
  ok: Promise<boolean>;
};
const sendingDrafts = new Map<string, SendingDraft[]>();
const SEND_FAILED = "Could not send this message. Keep it in the composer and retry.";

function forgetSendingDraft(key: string, draft: SendingDraft) {
  const pending = sendingDrafts.get(key);
  if (!pending) return;
  const remaining = pending.filter((candidate) => candidate !== draft);
  if (remaining.length === 0) sendingDrafts.delete(key);
  else sendingDrafts.set(key, remaining);
}

/** Pending attachments restore as a manual attach does; complete ones come back as descriptors. */
async function attachKeptImage(
  aui: ReturnType<typeof useAui>,
  image: StoredComposerAttachment,
): Promise<void> {
  if (image.file instanceof File) {
    await aui.composer.addAttachment(image.file);
    return;
  }
  await aui.composer.addAttachment({
    type: "image",
    name: image.name,
    contentType: image.contentType,
    content: [...(image.content ?? [])] as ThreadUserMessagePart[],
  });
}

const ThreadComponentsContext =
  createContext<ThreadComponents>(EMPTY_COMPONENTS);

/** The composer's placeholder; the app names the session's gem ("Message Lapis…"). */
export const ComposerPlaceholderContext = createContext("Send a message...");

/** Why the composer is closed while another chat starts or loads (shown as its placeholder); empty when open. */
export const ComposerLockContext = createContext("");

/** The chat's project folder and the agents on the network's other computers (agent@device), for @. */
export const ComposerHubContext = createContext<{
  workspace: string;
  remote: readonly NetworkAgent[];
  bundles?: readonly AgentBundleEntry[];
  sessionId?: string;
}>({
  workspace: "",
  remote: [],
});

export type SessionSkillEntry = {
  name: string;
  description: string;
  layer?: AgentSkill["layer"];
};

/**
 * Resolves the exact loadable and unloadable skills for the active session.
 * When live daemon state reports `agent.available_skills`, it is the source of
 * truth (it already applies the active agent's skill allowlist and includes
 * skills discovered outside GET /skills). Library metadata enriches descriptions.
 */
export function resolveSessionSkills(
  sessionState: SessionState | null | undefined,
  library: readonly AgentSkill[],
): { loadable: SessionSkillEntry[]; unloadable: SessionSkillEntry[] } {
  const byName = new Map<string, AgentSkill>();
  for (const skill of library) {
    if (skill?.name) byName.set(skill.name, skill);
  }
  const enrich = (name: string): SessionSkillEntry => {
    const known = byName.get(name);
    return {
      name,
      description: known?.description ?? "",
      layer: known?.layer,
    };
  };
  const agent = sessionState?.agent;
  const rawActive = agent && Array.isArray(agent.active_skills) ? agent.active_skills : null;
  const activeList = rawActive
    ? Array.from(new Set(rawActive.filter((item): item is string => typeof item === "string" && item.trim().length > 0)))
    : null;
  const activeSet = new Set(activeList ?? []);

  const rawAvailable = agent && Array.isArray(agent.available_skills) ? agent.available_skills : null;
  const availableList = rawAvailable
    ? Array.from(
        new Set(rawAvailable.filter((item): item is string => typeof item === "string" && item.trim().length > 0)),
      )
    : [];
  const loadable = availableList
    .filter((name) => !activeSet.has(name))
    .sort((a, b) => a.localeCompare(b))
    .map(enrich);
  const unloadable = (activeList ?? [])
    .slice()
    .sort((a, b) => a.localeCompare(b))
    .map(enrich);
  return {
    loadable,
    unloadable,
  };
}

/** Whether the session takes Send Now. A harness session does not. */
const SendNowAllowedContext = createContext(true);

/**
 * The new-chat layout (a centered composer and the welcome) shows for an empty chat whose stream
 * is open. While the stream connects the rows are not known yet, so the chat keeps the docked
 * layout until they are (#1451).
 */
export const isNewChatView = (rows: readonly ChatRow[], connection: ConnectionState): boolean =>
  rows.length === 0 && connection === "live";

export const composerStyle = {
  ["--thread-max-width" as string]: "44rem",
  ["--composer-bg" as string]:
    "color-mix(in oklab, var(--color-muted) 45%, var(--color-background))",
  ["--composer-radius" as string]: "var(--radius-md)",
  ["--composer-padding" as string]: "8px",
};

export const Thread: FC<ThreadProps> = ({
  components = EMPTY_COMPONENTS,
  agents = [],
  commands = [],
  commandCatalogStatus = "ready",
  onRetryCommands,
  onOpenPanel,
  onOpenWelcome,
  attachmentsEnabled = true,
  draftKey,
  queuePanel,
  composerNotice,
  harness = false,
}) => {
  const store = useChatStore();
  const isEmpty = !store.awaitingSnapshot && isNewChatView(store.rows, store.connection);

  return (
    <SendNowAllowedContext.Provider value={!harness}>
      <ThreadComponentsContext.Provider value={components}>
        <OpenPanelContext.Provider value={onOpenPanel}>
        <ThreadRoot
          isEmpty={isEmpty}
          agents={agents}
          commands={commands}
          commandCatalogStatus={commandCatalogStatus}
          onRetryCommands={onRetryCommands}
          onOpenPanel={onOpenPanel}
          onOpenWelcome={onOpenWelcome}
          attachmentsEnabled={attachmentsEnabled}
          draftKey={draftKey}
          queuePanel={queuePanel}
          composerNotice={composerNotice}
        />
        </OpenPanelContext.Provider>
      </ThreadComponentsContext.Provider>
    </SendNowAllowedContext.Provider>
  );
};

const ThreadRoot: FC<{
  isEmpty: boolean;
  agents: readonly AgentPoolEntry[];
  commands: readonly SlashCommand[];
  commandCatalogStatus: NonNullable<ThreadProps["commandCatalogStatus"]>;
  onRetryCommands: ThreadProps["onRetryCommands"];
  onOpenPanel: ((request: PanelOpenRequest) => void) | undefined;
  onOpenWelcome: (() => void) | undefined;
  attachmentsEnabled: boolean;
  draftKey: ThreadProps["draftKey"];
  queuePanel: ThreadProps["queuePanel"];
  composerNotice: ThreadProps["composerNotice"];
}> = ({
  isEmpty,
  agents,
  commands,
  commandCatalogStatus,
  onRetryCommands,
  onOpenPanel,
  onOpenWelcome,
  attachmentsEnabled,
  draftKey,
  queuePanel,
  composerNotice,
}) => {
  const { Welcome = ThreadWelcome, ComposerLeading } = useContext(ThreadComponentsContext);
  const viewportRef = useRef<HTMLDivElement>(null);
  const store = useChatStore();
  // The composer is docked while loading, even if the first snapshot will
  // put the mascot in the centered greeting. Wait for the actual layout.
  const layoutReady = !store.awaitingSnapshot && (isEmpty || store.rows.length > 0);
  const olderBanner = useOlderBanner(store.olderStatus);
  // Before the first snapshot nothing is on screen: the conversation's load line, or its failure, stands in for the
  // banner. A failed stream's line outranks a failed page of older rows.
  const banner = threadBanner(olderBanner, store.connection, store.rows.length, store.saved);
  // Retry: a failed connection reconnects; a failed page of older rows loads again.
  const retryBanner = () => {
    if (banner?.retry === "reconnect") store.retry();
    else void store.loadOlder().catch(() => {});
  };
  const scrollAnchorRef = useRef<object | null>(null);

  const userScrollRef = useRef(false);
  const touchStartYRef = useRef<number | null>(null);

  // A voice room's turns arrive from the room, not from this composer's runs:
  // when the room starts the chat jumps to the latest turn, and from there it
  // follows the bottom like any other reply.
  const voiceLive = useVoiceRoomLive();
  useEffect(() => {
    const viewport = viewportRef.current;
    if (voiceLive && viewport) viewport.scrollTo({ top: viewport.scrollHeight, behavior: "instant" });
  }, [voiceLive]);

  // Shared load-older trigger: only real user scroll intent, only at (or
  // near) the top of the viewport, and only when no older load is already in
  // flight or nothing is older. The store loads the page and extends the rows.
  const requestLoadOlder = (viewport: HTMLElement) => {
    if (
      viewport.scrollTop > 64 ||
      !userScrollRef.current ||
      scrollAnchorRef.current ||
      store.olderStatus === "loading" ||
      store.olderStatus === "complete"
    ) {
      return;
    }
    const anchor = {};
    scrollAnchorRef.current = anchor;
    void store.loadOlder()
      .catch(() => {})
      .finally(() => {
        if (scrollAnchorRef.current === anchor) scrollAnchorRef.current = null;
        userScrollRef.current = false;
      });
  };

  return (
    <ThreadPrimitive.Root
      className="aui-root aui-thread-root bg-transparent @container flex h-full flex-col"
      style={composerStyle}
    >
      <ThreadPrimitive.Viewport
        ref={viewportRef}
        onWheel={(event) => {
          if (event.deltaY >= 0) return;
          userScrollRef.current = true;
          // A wheel-up while already parked at scrollTop 0 cannot change
          // scrollTop, so no scroll event ever fires and the trigger below
          // would never run. That strands the view at the top of a window
          // whose older pages still exist — e.g. after a byte-capped
          // refresh replaced the window while the view sat at the top — so
          // the wheel-up itself has to count as the trigger.
          const viewport = viewportRef.current;
          if (viewport && viewport.scrollTop <= 64) requestLoadOlder(viewport);
        }}
        onTouchStart={(event) => {
          touchStartYRef.current = event.touches[0]?.clientY ?? null;
        }}
        onTouchMove={(event) => {
          userScrollRef.current = true;
          // Same strand as the wheel above: a finger dragged down at
          // scrollTop 0 cannot move the viewport, so no scroll event fires
          // and the drag itself has to count as the up-intent trigger.
          const startY = touchStartYRef.current;
          const y = event.touches[0]?.clientY;
          if (startY == null || y == null || y <= startY) return;
          const viewport = viewportRef.current;
          if (viewport && viewport.scrollTop <= 64) requestLoadOlder(viewport);
        }}
        onKeyDown={(event) => {
          if (!["ArrowUp", "PageUp", "Home"].includes(event.key)) return;
          userScrollRef.current = true;
          // Same strand as the wheel above: at scrollTop 0 these keys
          // cannot move the viewport, so no scroll event ever fires.
          const viewport = viewportRef.current;
          if (viewport && viewport.scrollTop <= 64) requestLoadOlder(viewport);
        }}
        onScroll={(event) => requestLoadOlder(event.currentTarget)}
        data-slot="aui_thread-viewport"
        data-thread-ready={layoutReady || undefined}
        className="relative flex flex-1 flex-col overflow-x-auto overflow-y-scroll scroll-pb-28"
      >
        <div className="mx-auto flex w-full max-w-(--thread-max-width) flex-1 flex-col px-4 pt-4">
          {/* Auto margins on the welcome and the footer center them together
              while the thread is empty, and unlike justify-center they never
              push the top out of reach when a tall hero overflows. */}
          {isEmpty ? (
            <div className="mt-auto">
              <Welcome />
            </div>
          ) : null}

          <div
            data-slot="aui_message-group"
            // A reply streams as several rows (text, tool steps, more text). Pieces that follow one
            // another read as one reply: tighter spacing, and only the last piece keeps the action row.
            className={cn(
              "mb-10 flex flex-col gap-y-5 empty:hidden",
              "[&>[data-role=assistant]+[data-role=assistant]]:-mt-2",
              "[&>[data-role=assistant]:has(+[data-role=assistant])_[data-slot$=assistant-message-footer]]:hidden",
              "[&>[data-role=assistant]:has(+[data-role=assistant])_[data-slot$=assistant-message-indicator]]:hidden",
            )}
          >
            <ThreadPrimitive.Messages>
              {() => <ThreadMessage />}
            </ThreadPrimitive.Messages>
          </div>

          <ThreadPrimitive.ViewportFooter
            className={cn(
              "aui-thread-viewport-footer safe-bottom flex flex-col gap-2.5 overflow-visible pb-4 md:pb-6",
              isEmpty
                ? "mb-auto bg-transparent"
                : "sticky bottom-0 z-10 mt-auto bg-background pt-2 dark:bg-black before:pointer-events-none before:absolute before:inset-x-0 before:-top-8 before:h-8 before:bg-gradient-to-t before:from-background before:to-transparent dark:before:from-black",
            )}
          >
            {composerNotice}
            {queuePanel}
            {/* Keep transient status in the sticky footer so its mount/unmount
                does not change the positions of transcript rows above it. */}
            {banner ? (
              <div
                data-slot="history-status"
                role={banner.kind === "error" ? "alert" : "status"}
                aria-live={banner.kind === "error" ? "assertive" : "polite"}
                className={cn(
                  "mx-auto flex w-full max-w-(--thread-max-width) items-center justify-between gap-3 rounded-md px-3 py-2 text-xs",
                  banner.kind === "error"
                    ? "bg-destructive/10 text-destructive"
                    : "text-muted-foreground bg-muted/50",
                )}
              >
                <span>{banner.message}</span>
                {banner.kind === "error" ? (
                  <Button type="button" size="sm" variant="outline" onClick={retryBanner} className="any-pointer-coarse:min-h-11">
                    Retry
                  </Button>
                ) : null}
              </div>
            ) : null}
            <ThreadScrollToBottom />
            <Composer
              leading={layoutReady && !isEmpty ? ComposerLeading : undefined}
              agents={agents}
              commands={commands}
              commandCatalogStatus={commandCatalogStatus}
              onRetryCommands={onRetryCommands}
              onOpenPanel={onOpenPanel}
              onOpenWelcome={onOpenWelcome}
              attachmentsEnabled={attachmentsEnabled}
              draftKey={draftKey}
            />
          </ThreadPrimitive.ViewportFooter>
        </div>
      </ThreadPrimitive.Viewport>
    </ThreadPrimitive.Root>
  );
};

const ThreadMessage: FC = () => {
  const {
    AssistantMessage: AssistantMessageComponent = AssistantMessage,
    SystemMessage: SystemMessageComponent = SystemMessage,
    UserMessage: UserMessageComponent = UserMessage,
  } = useContext(ThreadComponentsContext);
  const role = useAuiState((s) => s.message.role);
  const chatRowRole = useAuiState((s) => s.message.metadata.custom.chatRowRole);
  if (role === "user") return <UserMessageComponent />;
  if (role === "system" || chatRowRole === "system") return <SystemMessageComponent />;
  return <AssistantMessageComponent />;
};

const AuthenticatedMessageImage: FC<ImageMessagePartProps> = ({ image }) => <MessageImage image={image} />;

export const SystemMessage: FC = () => (
  <MessagePrimitive.Root
    data-slot="aui_system-message-root"
    data-role="system"
    className="fade-in slide-in-from-bottom-1 animate-in text-muted-foreground px-2 text-center text-sm duration-150"
  >
    <MessagePrimitive.Parts components={{ Text: UserText, Image: AuthenticatedMessageImage }} />
  </MessagePrimitive.Root>
);

const ThreadScrollToBottom: FC = () => {
  return (
    <ThreadPrimitive.ScrollToBottom asChild>
      <TooltipIconButton
        tooltip="Scroll to Bottom"
        variant="ghost"
        className="aui-thread-scroll-to-bottom bg-popover text-foreground hover:bg-accent dark:bg-popover dark:hover:bg-accent absolute -top-11 left-1/2 z-20 size-8 -translate-x-1/2 rounded-md p-1.5 shadow-md pointer-coarse:-top-13 pointer-coarse:size-11 disabled:hidden"
      >
        <ArrowCircleDownFilled className="size-4" aria-hidden="true" />
      </TooltipIconButton>
    </ThreadPrimitive.ScrollToBottom>
  );
};

const ThreadWelcome: FC = () => {
  return (
    <div className="aui-thread-welcome-root mb-6 flex flex-col items-center px-4 text-center">
      <h1 className="aui-thread-welcome-message-inner fade-in slide-in-from-bottom-1 animate-in fill-mode-both text-2xl font-semibold duration-200">
        How can I help you today?
      </h1>
    </div>
  );
};

const Composer: FC<{
  leading?: ComponentType | undefined;
  agents: readonly AgentPoolEntry[];
  commands: readonly SlashCommand[];
  commandCatalogStatus: NonNullable<ThreadProps["commandCatalogStatus"]>;
  onRetryCommands: ThreadProps["onRetryCommands"];
  onOpenPanel: ((request: PanelOpenRequest) => void) | undefined;
  onOpenWelcome: (() => void) | undefined;
  attachmentsEnabled: boolean;
  draftKey: ThreadProps["draftKey"];
}> = ({ leading: ComposerLeading, agents, commands, commandCatalogStatus, onRetryCommands, onOpenPanel, onOpenWelcome, attachmentsEnabled, draftKey }) => {
  const aui = useAui();
  // The mic starts the LiveKit room in this browser; /voice (the computer
  // running the agent listens) stays a typed command, and its status line shows.
  const terminalVoice = useVoiceMode();
  const voice = useRoomVoiceMode() ?? terminalVoice;
  const placeholder = useContext(ComposerPlaceholderContext);
  const isMobile = useIsMobile();
  // Text typed into a chat that is about to be swapped out would be lost, or
  // sent to the chat being left.
  const lock = useContext(ComposerLockContext);
  // A delayed submit can outlive the render that scheduled it.
  const lockRef = useRef(lock);
  lockRef.current = lock;
  const { workspace, remote: remoteAgents, bundles = [], sessionId } = useContext(ComposerHubContext);
  // The mic only exists where the session's live command list has /voice.
  const voiceAvailable = commands.some(
    (command) => command.name === "voice" && command.enabled !== false,
  );
  const permissionStop = usePendingPermissionCancellation();
  const respondToPermission = useContext(PermissionResponseContext);
  const store = useChatStore();
  const sendNowAllowed = useContext(SendNowAllowedContext);
  // The store always exposes sendNow; only a harness session turns Send Now off.
  const sendsNowAvailable = typeof store.sendNow === "function" && sendNowAllowed;
  // The submit under way came from Cmd/Ctrl+Enter: the message goes at once.
  const submitSendsNow = useRef(false);
  const composerEmpty = useAuiState((s) => s.composer.isEmpty);
  const slotMode = composerSlotMode(composerEmpty, store.running, voiceAvailable ? voice : null, Boolean(permissionStop));
  const isRunning = store.running;
  const composerText = useAuiState((s) => s.composer.text);
  const composerRevisionKey = useAuiState((s) =>
    composerRevisionSignature(s.composer.text, s.composer.attachments),
  );
  const composerImages = useAuiState(
    useShallow((s) => s.composer.attachments),
  );
  const [orphanTokenNotice, setOrphanTokenNotice] = useState<string | null>(
    null,
  );
  const [draftRestoreSnapshot, setDraftRestoreSnapshot] = useState<{
    key: string | null;
    text: string;
  } | null>(null);
  const restoredDraft = useRef<{ key: string | null; text: string } | null>(null);
  const lastRestoredDraftKey = useRef<string | null | undefined>(undefined);
  const skipEmptyDraftPersist = useRef<{ key: string } | null>(null);
  const [busySubmitError, setBusySubmitError] = useState<string | null>(null);
  const [queuedForApproval, setQueuedForApproval] = useState(false);
  const pendingApprovalSeen = useRef(false);
  const [visibleApproval, setVisibleApproval] = useState<string | null>(null);
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent<{ id: string; visible: boolean }>).detail;
      setVisibleApproval((current) => detail.visible ? detail.id : current === detail.id ? null : current);
    };
    window.addEventListener("permission-card-visibility", listener);
    return () => window.removeEventListener("permission-card-visibility", listener);
  }, []);

  useLayoutEffect(() => {
    let cancelled = false;
    const key = draftKey ?? null;
    // Capability changes can rerun this effect after the attachment adapter
    // has already rewritten the image tokens. Restore each key once so a
    // single retained image cannot be attached twice.
    if (lastRestoredDraftKey.current === key) return;
    // Token lines belong to attachments, and attachments do not live in the
    // text draft. Strip them first, then restore what the same tab kept.
    let draftText = loadComposerDraft(key) ?? "";
    // A draft that is being sent already shows as a row in the thread. Keep the
    // saved copy, but do not put it in the box a second time (#1617).
    const sending = key
      ? sendingDrafts.get(key)?.find((pending) => pending.text === draftText)
      : undefined;
    if (key && sending && sending.text === draftText) {
      skipEmptyDraftPersist.current = { key };
      draftText = "";
      void sending.ok.then(async (ok) => {
        if (ok || !mounted.current || currentDraftKeyRef.current !== key) return;
        retryInput.current = sending.retry;
        await putDraftBackRef.current?.(key, sending.text, sending.attachments);
        setBusySubmitError(SEND_FAILED);
      });
    }
    const restored = stripImageTokens(draftText);
    setDraftRestoreSnapshot({ key, text: draftText });
    restoredDraft.current = { key, text: restored.text };
    if (aui.composer.getState().text !== restored.text) {
      aui.composer.setText(restored.text);
    }
    const restoreImages = async () => {
      const keptImages = loadComposerAttachments(key);
      if (keptImages.length === 0) {
        keptImages.push(...(await loadPersistedComposerAttachments(key)));
      }
      if (cancelled) return;
      if (attachmentsEnabled || keptImages.length === 0) {
        lastRestoredDraftKey.current = key;
      }
      setOrphanTokenNotice(
        orphanImageNotice(restored.tokenCount, attachmentsEnabled ? keptImages.length : 0),
      );
      if (keptImages.length === 0 || !attachmentsEnabled) return;

      // The runtime can put its own copy of the text back after the strip
      // above, and text typed next to a bare token shares its line. Let the
      // runtime finish its swap, then take the stale tokens off the text as
      // it is right now.
      await Promise.resolve();
      if (cancelled) return;
      const live = stripImageTokens(aui.composer.getState().text);
      const inline = stripLeadingImageTokens(live.text, keptImages.length - live.tokenCount);
      if (live.tokenCount + inline.count > 0) aui.composer.setText(inline.text);

      // Re-add each kept image; the token synchronizer rewrites fresh
      // [imageN] tokens, so text and attachments never disagree.
      let restoredImageCount = 0;
      for (const image of keptImages) {
        try {
          await attachKeptImage(aui, image);
          restoredImageCount += 1;
        } catch {
          // Continue restoring the remaining images after one fails.
        }
      }
      if (!cancelled) {
        setOrphanTokenNotice(
          orphanImageNotice(restored.tokenCount, restoredImageCount),
        );
      }
    };
    void restoreImages();
    return () => {
      cancelled = true;
    };
  }, [aui, draftKey, attachmentsEnabled]);

  // Keep the per-key image retention in step with the composer; a session
  // switch drops the runtime, the next mount reads this back.
  useEffect(() => {
    // Do not let the initial empty composer erase IndexedDB while restoration
    // is still reading this draft's stored attachments.
    if (restoredDraft.current?.key === (draftKey ?? null)) return;
    void saveComposerAttachments(
      draftKey ?? null,
      collectImageAttachments(composerImages),
    );
  }, [composerImages, draftKey]);

  // The orphan notice describes the restored draft; the first user edit or
  // send after the restore retires it.
  useEffect(() => {
    if (restoredDraft.current !== null) return;
    setOrphanTokenNotice(null);
  }, [composerText]);

  useEffect(() => {
    const key = draftKey ?? null;
    const restore = restoredDraft.current;
    if (restore?.key === key) {
      // setText publishes through the external store; don't let this effect's
      // stale render write an empty value over a draft being restored.
      if (composerText !== restore.text) return;
      restoredDraft.current = null;
    }
    if (!key) return;
    if (composerText.length === 0 && skipEmptyDraftPersist.current?.key === key) {
      // assistant-ui clears the input as soon as submit starts. Keep the
      // durable copy until transport or daemon queue admission is confirmed.
      skipEmptyDraftPersist.current = null;
      return;
    }
    if (composerText.length > 0 && skipEmptyDraftPersist.current?.key === key) {
      skipEmptyDraftPersist.current = null;
    }
    saveComposerDraft(key, composerText);
  }, [composerText, draftKey]);

  const composerRevisionRef = useRef(0);
  const observedComposerRevisionKeyRef = useRef(composerRevisionKey);
  if (observedComposerRevisionKeyRef.current !== composerRevisionKey) {
    composerRevisionRef.current += 1;
    observedComposerRevisionKeyRef.current = composerRevisionKey;
  }
  const currentDraftKeyRef = useRef(draftKey ?? null);
  currentDraftKeyRef.current = draftKey ?? null;
  const composerFormId = useId();
  const composerFormRef = useRef<HTMLFormElement | null>(null);
  const pendingPluginSubmitRef = useRef<PendingPluginSubmission | null>(null);
  const normalPluginFallbackRef = useRef<{ text: string; session: string | null } | null>(null);
  const cancelPendingPluginSubmit = () => {
    const pending = pendingPluginSubmitRef.current;
    if (!pending) return;
    window.clearTimeout(pending.timer);
    pendingPluginSubmitRef.current = null;
  };
  const replayPendingPluginSubmit = (normalFallback: boolean) => {
    const pending = pendingPluginSubmitRef.current;
    if (!pending) return;
    cancelPendingPluginSubmit();
    if (
      lockRef.current ||
      currentDraftKeyRef.current !== pending.session ||
      aui.composer.getState().text !== pending.text
    ) return;
    if (normalFallback) normalPluginFallbackRef.current = pending;
    submitSendsNow.current = pending.sendsNow;
    try {
      const form = composerFormRef.current ?? document.getElementById(composerFormId);
      if (form instanceof HTMLFormElement) form.requestSubmit();
    } finally {
      submitSendsNow.current = false;
      if (normalFallback) normalPluginFallbackRef.current = null;
    }
  };
  const composerWithOptionalSubscribe = aui.composer as typeof aui.composer & {
    subscribe?: (listener: () => void) => () => void;
  };
  useLayoutEffect(() => {
    const observeComposerChange = () => {
      const state = aui.composer.getState();
      const key = composerRevisionSignature(state.text, state.attachments);
      if (observedComposerRevisionKeyRef.current !== key) {
        composerRevisionRef.current += 1;
        observedComposerRevisionKeyRef.current = key;
      }
    };
    const unsubscribeClient = aui.subscribe(observeComposerChange);
    const unsubscribeComposer = composerWithOptionalSubscribe.subscribe?.(observeComposerChange);
    return () => {
      unsubscribeClient();
      unsubscribeComposer?.();
    };
  }, [aui, aui.composer]);

  // A bare /welcome opens the local guide; panel commands open Settings and post
  // no text. Any other line is sent exactly as typed. Runs on form submit and Send.
  const openPanelFromComposer = (event: { preventDefault: () => void }) => {
    const { text, attachments } = aui.composer.getState();
    if (
      onOpenWelcome &&
      attachments.length === 0 &&
      text.trim().toLowerCase() === "/welcome"
    ) {
      event.preventDefault();
      aui.composer.setText("");
      onOpenWelcome();
      return;
    }
    if (!onOpenPanel) return;
    const request =
      attachments.length === 0 ? panelCommandRequest(text, commands) : null;
    if (!request) return;
    event.preventDefault();
    aui.composer.setText("");
    onOpenPanel(request);
  };

  const pluginSnapshot = usePlugins();
  const { plugins } = pluginSnapshot;
  const pluginCommandsReady = pluginCommandCatalogReady(commandCatalogStatus);
  const reserved = useMemo(
    () => reservedCommandKeys(commands),
    [commands],
  );
  const pluginEntries = useMemo(
    () => pluginCommandsReady ? pluginCommandEntries(plugins, reserved) : [],
    [pluginCommandsReady, plugins, reserved],
  );
  const pluginConflicts = useMemo(
    () => pluginCommandsReady ? pluginCommandConflicts(plugins, reserved) : [],
    [pluginCommandsReady, plugins, reserved],
  );
  const reportedPluginConflicts = useRef(new Set<string>());
  useEffect(() => {
    const current = new Set<string>();
    const newConflicts = pluginConflicts.filter((conflict) => {
      const key = JSON.stringify([
        conflict.commandName.toLowerCase(),
        conflict.winnerPluginId,
        conflict.pluginId,
      ]);
      current.add(key);
      return !reportedPluginConflicts.current.has(key);
    });
    reportedPluginConflicts.current = current;
    warnPluginCommandConflicts(newConflicts);
  }, [pluginConflicts]);
  const rendererOwnershipConflicts = useMemo(
    () => pluginCommandCatalogReady(commandCatalogStatus) ? rendererConflicts(plugins) : [],
    [commandCatalogStatus, plugins],
  );
  const reportedRendererConflicts = useRef(new Set<string>());
  useEffect(() => {
    const current = new Set<string>();
    const newConflicts = rendererOwnershipConflicts.filter((conflict) => {
      const key = JSON.stringify([
        conflict.kind,
        conflict.name,
        conflict.winnerPluginId,
        conflict.pluginId,
      ]);
      current.add(key);
      return !reportedRendererConflicts.current.has(key);
    });
    reportedRendererConflicts.current = current;
    warnRendererConflicts(newConflicts);
  }, [rendererOwnershipConflicts]);

  // A loaded plugin's /command typed in the composer runs here instead of
  // going to the agent. Returns true when it handled the submit.
  const runPluginCommand = (event: { preventDefault: () => void }) => {
    const state = aui.composer.getState();
    if (state.attachments.length > 0) return false;
    const draft = state.text;
    const commandSession = draftKey ?? null;
    const normalFallback = normalPluginFallbackRef.current;
    if (normalFallback?.session === commandSession && normalFallback.text === draft) return false;
    if (normalFallback) normalPluginFallbackRef.current = null;
    const pending = pendingPluginSubmitRef.current;
    if (pending && (pending.session !== commandSession || pending.text !== draft)) {
      cancelPendingPluginSubmit();
    }
    if (pluginCommandSubmissionPending(draft, commandCatalogStatus, pluginSnapshot, reserved, Boolean(draftKey))) {
      event.preventDefault();
      const pendingSubmission = pendingPluginSubmitRef.current;
      if (!pendingSubmission) {
        const form = composerFormRef.current ?? document.getElementById(composerFormId);
        if (!(form instanceof HTMLFormElement)) return true;
        const timer = window.setTimeout(
          () => replayPendingPluginSubmit(true),
          PLUGIN_COMMAND_SUBMISSION_WAIT_MS,
        );
        pendingPluginSubmitRef.current = {
          text: draft,
          session: commandSession,
          timer,
          sendsNow: submitSendsNow.current,
        };
      } else if (submitSendsNow.current) {
        pendingSubmission.sendsNow = true;
      }
      return true;
    }
    cancelPendingPluginSubmit();
    const match = matchPluginCommand(draft, pluginEntries);
    if (!match) return false;
    event.preventDefault();
    if (commandSession) {
      saveComposerDraft(commandSession, draft);
      skipEmptyDraftPersist.current = { key: commandSession };
    }
    aui.composer.setText("");
    composerRevisionRef.current += 1;
    observedComposerRevisionKeyRef.current = composerRevisionSignature("", state.attachments);
    const clearedRevision = composerRevisionRef.current;
    const fail = (error: unknown) => {
      const current = pluginRegistry.getSnapshot().plugins.find((record) => record.id === match.entry.pluginId);
      if (current?.k !== match.entry.k) return;
      if (
        canRestorePluginCommandDraft(
          composerRevisionRef.current,
          clearedRevision,
          currentDraftKeyRef.current,
          commandSession,
        ) &&
        aui.composer.getState().text === ""
      ) {
        aui.composer.setText(draft);
      }
      logPluginFailure(match.entry.pluginId, `command /${match.entry.name} failed`, error);
      match.entry.k.toast(pluginCommandFailure(match.entry.name, error));
    };
    const clearSavedDraft = () => {
      if (
        commandSession &&
        canRestorePluginCommandDraft(
          composerRevisionRef.current,
          clearedRevision,
          currentDraftKeyRef.current,
          commandSession,
        ) &&
        loadComposerDraft(commandSession) === draft
      ) {
        saveComposerDraft(commandSession, "");
      }
    };
    try {
      const result = match.entry.run(match.args);
      void Promise.resolve(result).then(clearSavedDraft, fail);
    } catch (error) {
      fail(error);
    }
    return true;
  };

  useEffect(() => {
    const pending = pendingPluginSubmitRef.current;
    if (!pending) return;
    const state = aui.composer.getState();
    if (pending.session !== (draftKey ?? null) || pending.text !== state.text) {
      cancelPendingPluginSubmit();
      return;
    }
    if (!pluginCommandSubmissionPending(pending.text, commandCatalogStatus, pluginSnapshot, reserved, Boolean(draftKey))) {
      replayPendingPluginSubmit(false);
    }
  }, [aui, commandCatalogStatus, composerText, draftKey, pluginSnapshot, reserved]);

  useEffect(() => () => {
    const pending = pendingPluginSubmitRef.current;
    if (pending) window.clearTimeout(pending.timer);
  }, []);

  const submitBusyMessage = (event: {
    preventDefault: () => void;
    defaultPrevented?: boolean;
  }) => {
    sendFromComposer(event);
  };

  // Each composer send is one input under a new web id, sent to the chat store.
  // The composer clears as soon as the pending row shows (an agent on another
  // computer can take a minute to answer); a failed send puts the draft back. While a turn runs the daemon queues the
  // input. Cmd/Ctrl+Enter also asks for Send Now; the flag is read before the
  // first await, while the submit handler is still running.
  const sendInFlight = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  // Keep the active draft's exact body and ID through an ambiguous POST
  // failure. A changed text/attachment fingerprint gets its own ID; confirmed
  // sends release the cached body so a later intentional duplicate is new.
  const retryInput = useRef<{ fingerprint: string; input: InputRequest } | null>(null);
  const sendThroughStore = async (wantsSendNow: boolean) => {
    if (sendInFlight.current) return;
    const state = aui.composer.getState();
    const hasContent = state.text.trim().length > 0 || state.attachments.length > 0;
    if (hasPendingApproval(store.rows) && hasContent) {
      pendingApprovalSeen.current = true;
      setQueuedForApproval(true);
      setBusySubmitError(null);
      return;
    }
    const action = composerAction({ running: store.running, hasContent });
    if (action !== "send" && action !== "queue") return;
    const fingerprint = JSON.stringify({
      text: state.text,
      attachmentIds: state.attachments.map((attachment) => attachment.id),
    });
    sendInFlight.current = true;
    setBusySubmitError(null);
    try {
      let input = retryInput.current?.fingerprint === fingerprint
        ? retryInput.current.input
        : undefined;
      if (!input) {
        const attachments = await Promise.all(
          state.attachments.map(async (attachment) => {
            if (attachment.content) return attachment;
            if (attachment.type === "image" && attachment.status.type === "requires-action") {
              return imageAttachmentAdapter.send(attachment as PendingAttachment);
            }
            throw new Error("Attachment is not ready to send");
          }),
        );
        input = {
          id: newInputId(WEB_INPUT_PREFIX),
          text: state.text,
          attachments: toInputAttachments(attachments),
          ...(isGoalText(state.text) ? { goal_reply_id: newGoalReplyId() } : {}),
        };
        retryInput.current = { fingerprint, input };
      }
      const posted = store.send(input);
      const key = currentDraftKeyRef.current;
      const current = aui.composer.getState();
      const currentFingerprint = JSON.stringify({
        text: current.text,
        attachmentIds: current.attachments.map((attachment) => attachment.id),
      });
      const clears = currentFingerprint === fingerprint;
      const sendingDraft: SendingDraft | null = key && clears
        ? {
            text: state.text,
            attachments: state.attachments,
            retry: retryInput.current && { ...retryInput.current },
            ok: posted.then(() => true, () => false),
          }
        : null;
      if (clears) {
        if (key && sendingDraft) {
          // The saved draft stays until the send is confirmed.
          sendingDrafts.set(key, [...(sendingDrafts.get(key) ?? []), sendingDraft]);
          skipEmptyDraftPersist.current = { key };
        }
        void aui.composer.reset();
      }
      try {
        await posted;
      } catch (error) {
        if (key && sendingDraft) forgetSendingDraft(key, sendingDraft);
        if (clears) await putDraftBack(key, state.text, state.attachments);
        throw error;
      }
      retryInput.current = null;
      if (key && clears) {
        if (sendingDraft) forgetSendingDraft(key, sendingDraft);
        if (loadComposerDraft(key) === state.text) saveComposerDraft(key, "");
      }
      if (wantsSendNow && sendsNowAvailable) {
        await store.sendNow(input.id).catch((reason) => {
          const detail =
            reason instanceof Error && reason.message
              ? reason.message
              : "Send Now could not be confirmed.";
          setBusySubmitError(`Message is queued. ${detail}`);
        });
      }
    } catch {
      setBusySubmitError(SEND_FAILED);
    } finally {
      sendInFlight.current = false;
    }
  };

  useEffect(() => {
    if (hasPendingApproval(store.rows)) pendingApprovalSeen.current = true;
    if (!hasPendingApproval(store.rows) && queuedForApproval && pendingApprovalSeen.current) {
      pendingApprovalSeen.current = false;
      setQueuedForApproval(false);
      void sendThroughStore(false);
    }
  }, [store.rows, queuedForApproval]);

  const pendingApproval = store.rows.flatMap((row) => row.parts.flatMap((part) => {
    if (part.type === "tool-call" && part.tool_name === "request_permission" && part.result === undefined &&
        part.chat_stream_args_preview === undefined && typeof part.args === "object" && part.args !== null) {
      return [{ id: part.tool_call_id, args: part.args as PermissionArgs }];
    }
    if (part.type === "prompt" && row.kind === "prompt" && row.role === "system" && row.status === "open" &&
        typeof part.data === "object" && part.data !== null && !Array.isArray(part.data) && !("resolution" in part.data)) {
      return [{ id: part.prompt_id, args: part.data as PermissionArgs }];
    }
    return [];
  }));
  const answerAndSend = async (decision: "approve" | "deny") => {
    if (!respondToPermission || pendingApproval.length !== 1) return;
    const { id, args } = pendingApproval[0];
    try {
      const outcome = await respondToPermission(id, args, {
        decision, scope: "once",
        ...(args.tool_id ? { tool_id: args.tool_id } : {}),
        ...(args.permission_id ? { permission_id: args.permission_id } : {}),
      });
      if (outcome !== "answered") setBusySubmitError("The approval changed before it could be answered. Try again.");
    } catch (reason) {
      setBusySubmitError(isBiometricApprovalRequiredError(reason)
        ? reason.message
        : "Could not answer the pending approval. Try again.");
    }
  };
  const queuedMessageHasContent = aui.composer.getState().text.trim().length > 0 ||
    aui.composer.getState().attachments.length > 0;

  /** A failed send returns its text and images, unless the box has new content. */
  const putDraftBack = async (
    key: string | null,
    text: string,
    attachments: Parameters<typeof collectImageAttachments>[0],
  ) => {
    const images = collectImageAttachments(attachments);
    if (!mounted.current || currentDraftKeyRef.current !== key) {
      // This thread is gone. Save the draft for the next visit.
      if (!loadComposerDraft(key)) saveComposerDraft(key, text);
      void saveComposerAttachments(key, images);
      return;
    }
    const box = aui.composer.getState();
    // A quick failure can still read the sent draft: the reset publishes late.
    const sent = new Set(attachments.map((attachment) => attachment.id));
    if (box.text !== "" && box.text !== text) return;
    if (box.attachments.some((attachment) => !sent.has(attachment.id))) return;
    const draft = images.length > 0 ? stripImageTokens(text).text : text;
    aui.composer.setText(draft);
    for (const image of images) await attachKeptImage(aui, image).catch(() => {});
    // The runtime publishes a new draft later than the calls above. Text is
    // known here; re-added images get their ids once that has happened.
    if (images.length > 0) await new Promise((resolve) => setTimeout(resolve, 0));
    if (retryInput.current) {
      // The same draft again: a retry keeps the input id.
      retryInput.current.fingerprint = JSON.stringify({
        text: images.length > 0 ? aui.composer.getState().text : draft,
        attachmentIds: aui.composer.getState().attachments.map((attachment) => attachment.id),
      });
    }
  };

  // The restore effect above runs before this render's callbacks exist.
  const putDraftBackRef = useRef<typeof putDraftBack | null>(null);
  putDraftBackRef.current = putDraftBack;

  // A panel command or /welcome opens its panel and is not sent. Anything else is
  // sent through the store; assistant-ui's own send must not also run, so the event is prevented.
  const sendFromComposer = (event: {
    preventDefault: () => void;
    defaultPrevented?: boolean;
  }) => {
    if (runPluginCommand(event)) return;
    openPanelFromComposer(event);
    if (event.defaultPrevented) return;
    event.preventDefault();
    void sendThroughStore(submitSendsNow.current && sendNowAllowed);
  };

  const stopRun = () => {
    store.stop().catch(() => {
      setBusySubmitError("Could not stop the run. Try again.");
    });
  };

  const handleComposerSubmit = (event: {
    preventDefault: () => void;
    defaultPrevented?: boolean;
  }) => {
    sendFromComposer(event);
  };

  // Picking a panel command in the slash menu (Enter or click) opens its tab
  // instead of leaving "/config" in the box for a second Enter.
  const openPanelForItem = (item: {
    id: string;
    metadata?: Record<string, unknown> | undefined;
  }) => {
    // Plugin commands are inserted as text and run on submit, not from here.
    if (item.metadata?.category === "plugins") return;
    const insert = item.metadata?.insertText;
    const commandText = `/${typeof insert === "string" ? insert : item.id}`;
    if (
      onOpenWelcome &&
      aui.composer.getState().attachments.length === 0 &&
      commandText.trim().toLowerCase() === "/welcome"
    ) {
      aui.composer.setText("");
      onOpenWelcome();
      return;
    }
    if (!onOpenPanel || aui.composer.getState().attachments.length > 0) return;
    const request = panelCommandRequest(
      commandText,
      commands,
    );
    if (!request) return;
    aui.composer.setText("");
    onOpenPanel(request);
  };

  const [skillLibrary, setSkillLibrary] = useState<readonly AgentSkill[]>([]);
  const [sessionSkillState, setSessionSkillState] = useState<{
    sessionId: string | undefined;
    state: SessionState | null;
  }>({ sessionId: undefined, state: null });
  const [skillsLoading, setSkillsLoading] = useState(false);
  const loadedLibraryWorkspace = useRef<string | null>(null);
  const loadedSessionSkillId = useRef<string | undefined>(undefined);
  const skillsFetchIdRef = useRef(0);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const needsSkillsCatalog = /^\/(?:sk|skill|skills)(?:\s|$)/i.test(composerText.trimStart());

  useEffect(() => {
    if (sessionSkillState.sessionId !== sessionId) {
      loadedSessionSkillId.current = undefined;
      setSessionSkillState({ sessionId, state: null });
    }
  }, [sessionId, sessionSkillState.sessionId]);

  useEffect(() => {
    if (!needsSkillsCatalog) return;
    const fetchId = ++skillsFetchIdRef.current;
    const needLibrary = loadedLibraryWorkspace.current !== workspace;
    const needInitialSession = Boolean(sessionId) && loadedSessionSkillId.current !== sessionId;
    if (needInitialSession || (!sessionId && needLibrary)) {
      setSkillsLoading(true);
    }
    const libraryPromise = needLibrary
      ? engineApi.listSkills(workspace)
      : Promise.resolve(null);
    const statePromise = sessionId
      ? engineApi.getSessionState(sessionId)
      : Promise.resolve(null);
    void Promise.allSettled([statePromise, libraryPromise])
      .then(([stateResult, libraryResult]) => {
        if (!mountedRef.current || skillsFetchIdRef.current !== fetchId) return;
        if (libraryResult.status === "fulfilled" && libraryResult.value && Array.isArray(libraryResult.value.skills)) {
          loadedLibraryWorkspace.current = workspace;
          setSkillLibrary(libraryResult.value.skills);
        }
        if (sessionId && stateResult.status === "fulfilled" && stateResult.value) {
          loadedSessionSkillId.current = sessionId;
          setSessionSkillState({ sessionId, state: stateResult.value });
        }
      })
      .finally(() => {
        if (mountedRef.current && skillsFetchIdRef.current === fetchId) {
          setSkillsLoading(false);
        }
      });
  }, [needsSkillsCatalog, sessionId, workspace]);

  const { loadable: loadableSkills, unloadable: unloadableSkills } = useMemo(
    () =>
      resolveSessionSkills(
        sessionSkillState.sessionId === sessionId ? sessionSkillState.state : null,
        skillLibrary,
      ),
    [sessionId, sessionSkillState, skillLibrary],
  );

  const commandItems = useMemo<readonly ComposerPaletteItem[]>(
    () => {
      const visibleCommands = webPaletteCommands(commands)
        .filter((command) => command.enabled !== false && command.name)
        .sort((left, right) => {
          const categoryCompare = (left.category || "system").localeCompare(
            right.category || "system",
          );
          return categoryCompare || left.name.localeCompare(right.name);
        });
      const activeHubAgents = agents.filter(
        (agent) =>
          agent.name &&
          agent.active &&
          (!workspace || !agent.project || agent.project.replace(/\/+$/, "") === workspace.replace(/\/+$/, "")),
      );

      return visibleCommands.flatMap((command) => {
        const aliases = command.aliases?.filter(Boolean) ?? [];
        const category = command.category || "system";
        const subcommands =
          command.subcommands?.filter((item) => item.name.trim()) ?? [];
        const parameterOptions = (command.parameters ?? []).flatMap(
          (parameter) =>
            (parameter.choices ?? []).filter(Boolean).map((choice) => ({
              choice,
              parameterName: parameter.name,
              description:
                parameter.description ||
                `Choose a ${prettyCommandName(parameter.name).toLowerCase()}`,
            })),
        );
        const nestedCount = subcommands.length + parameterOptions.length;
        const parent: ComposerPaletteItem = {
          id: command.name,
          label: prettyCommandName(command.name),
          description:
            command.description ||
            (nestedCount > 0
              ? `${nestedCount} option${nestedCount === 1 ? "" : "s"}`
              : "Run this command"),
          type: "command",
          searchText: [command.name, ...aliases, command.description]
            .filter(Boolean)
            .join(" "),
          secondary: commandSecondary(command),
          insertText: command.name,
          category,
          aliases,
          depth: 0,
          icon: "command",
        };

        const nestedSubcommands: ComposerPaletteItem[] = [];
        for (const [index, subcommand] of subcommands.entries()) {
          const subName = subcommand.name.trim();
          const subLower = subName.toLowerCase();
          const isSkillSlot =
            command.name.toLowerCase() === "skills" &&
            (subLower === "load" || subLower === "unload");
          const isAgentSetSlot =
            command.name.toLowerCase() === "agent" && subLower === "set";

          nestedSubcommands.push({
            id: `${command.name}::${subName}::${index}`,
            label: subName,
            description: subcommand.description || "Run this subcommand",
            type: "command",
            searchText: [
              command.name,
              ...aliases,
              subName,
              subcommand.args,
              subcommand.description,
            ]
              .filter(Boolean)
              .join(" "),
            insertText: `${command.name} ${subName}`,
            commandPath: command.name,
            parentId: command.name,
            category,
            strictArgSlot: isSkillSlot,
            depth: 1,
            args: subcommand.args,
            icon: "command",
          });

          if (isSkillSlot) {
            const slotSkills = subLower === "unload" ? unloadableSkills : loadableSkills;
            for (const skill of slotSkills) {
              nestedSubcommands.push({
                id: `${command.name}::${subName}::skill::${skill.name}`,
                label: skill.name,
                description:
                  skill.description ||
                  (subLower === "unload" ? "Unload active skill" : "Load skill on active agent"),
                type: "command",
                searchText: [skill.name, skill.description]
                  .filter(Boolean)
                  .join(" "),
                secondary: subLower === "unload" ? "loaded" : skill.layer,
                insertText: `${command.name} ${subName} ${skill.name}`,
                commandPath: `${command.name} ${subName}`,
                parentId: command.name,
                subcommand: subLower,
                category,
                depth: 2,
                icon: "command",
              });
            }
            continue;
          }

          if (isAgentSetSlot) {
            for (const bundle of bundles) {
              if (!bundle.name) continue;
              nestedSubcommands.push({
                id: `${command.name}::${subName}::agent::${bundle.name}`,
                label: bundle.name,
                description: bundle.description || bundle.display_name || "Agent bundle",
                type: "command",
                searchText: [bundle.name, bundle.display_name, bundle.description]
                  .filter(Boolean)
                  .join(" "),
                insertText: `${command.name} ${subName} ${bundle.name}`,
                commandPath: `${command.name} ${subName}`,
                parentId: command.name,
                subcommand: subLower,
                category,
                depth: 2,
                icon: "agent",
              });
            }
            continue;
          }

          const pipeChoices = extractPipeChoices(subcommand.args);
          if (pipeChoices.length > 0) {
            for (const choice of pipeChoices) {
              nestedSubcommands.push({
                id: `${command.name}::${subName}::choice::${choice}`,
                label: choice,
                description: subcommand.description || `Run /${command.name} ${subName} ${choice}`,
                type: "command",
                searchText: [choice, subName, command.name].join(" "),
                insertText: `${command.name} ${subName} ${choice}`,
                commandPath: `${command.name} ${subName}`,
                parentId: command.name,
                subcommand: subLower,
                category,
                depth: 2,
                icon: "command",
              });
            }
            continue;
          }

          const firstArgToken = subcommand.args?.trim().split(/\s+/, 1)[0] ?? "";
          if (
            command.name.toLowerCase() === "hub" &&
            /^<(?:agent|identity|name)(?:\|all)?>$/i.test(firstArgToken)
          ) {
            if (/\|all>$/i.test(firstArgToken)) {
              nestedSubcommands.push({
                id: `${command.name}::${subName}::agent::all`,
                label: "all",
                description: "Every active agent in this project",
                type: "command",
                searchText: "all every agent",
                insertText: `${command.name} ${subName} all`,
                commandPath: `${command.name} ${subName}`,
                parentId: command.name,
                subcommand: subLower,
                category,
                depth: 2,
                icon: "broadcast",
              });
            }
            for (const agent of activeHubAgents) {
              nestedSubcommands.push({
                id: `${command.name}::${subName}::agent::${agent.name}`,
                label: agent.name,
                description:
                  agent.personality ||
                  (agent.agent_type && roleNameFromBundles(agent.agent_type, bundles)) ||
                  "Online Kollab agent",
                type: "command",
                searchText: [agent.name, agent.identity, agent.personality]
                  .filter(Boolean)
                  .join(" "),
                status: agentStatus(agent.state),
                insertText: `${command.name} ${subName} ${agent.name}`,
                commandPath: `${command.name} ${subName}`,
                parentId: command.name,
                subcommand: subLower,
                category,
                depth: 2,
                icon: "agent",
              });
            }
          }
        }

        const nestedParameters: ComposerPaletteItem[] = parameterOptions.map(
          ({ choice, parameterName, description }, index) => ({
            id: `${command.name}::${parameterName}::${choice}::${index}`,
            label: choice,
            description,
            type: "command",
            searchText: [
              command.name,
              ...aliases,
              parameterName,
              choice,
              description,
            ]
              .filter(Boolean)
              .join(" "),
            insertText: `${command.name} ${choice}`,
            commandPath: command.name,
            parentId: command.name,
            category,
            depth: 1,
            secondary: parameterName,
            icon: "command",
          }),
        );

        return [parent, ...nestedSubcommands, ...nestedParameters];
      });
    },
    [commands, loadableSkills, unloadableSkills, bundles, agents, workspace],
  );

  const pluginItems = useMemo(
    () => pluginCommandItems(pluginEntries, prettyCommandName),
    [pluginEntries],
  );
  const paletteItems = useMemo<readonly ComposerPaletteItem[]>(
    () => [...commandItems, ...pluginItems],
    [commandItems, pluginItems],
  );
  const slashNotice = pluginCommandSubmissionPending(
    composerText,
    commandCatalogStatus,
    pluginSnapshot,
    reserved,
    Boolean(draftKey),
  ) && commandCatalogStatus !== "loading"
    ? "Loading plugin commands."
    : slashCatalogNotice(commandCatalogStatus, pluginItems.length > 0);

  // While a turn runs, Enter admits this message to the daemon queue for the
  // next turn. Cmd+Enter (Ctrl+Enter off a Mac) admits it and requests Send
  // Now for that batch. This runs after the message box's own handler: an
  // Enter the slash or @ menu took has its default prevented, and Shift+Enter
  // still starts a new line.
  const handleBusyEnter = (event: KeyboardEvent<HTMLDivElement>) => {
    if (
      event.key !== "Enter" ||
      event.shiftKey ||
      event.defaultPrevented ||
      !isRunning ||
      event.nativeEvent.isComposing ||
      event.nativeEvent.keyCode === 229 ||
      !(event.target instanceof HTMLTextAreaElement)
    ) {
      return;
    }
    event.preventDefault();
    // The submit handler runs inside requestSubmit and reads this at once.
    submitSendsNow.current = event.metaKey || event.ctrlKey;
    event.target.form?.requestSubmit();
    submitSendsNow.current = false;
  };

  const agentItems = useMemo<readonly ComposerPaletteItem[]>(() => {
    // A hub mesh is one project folder: a live agent in another folder never hears this chat.
    const folder = (path: string) => path.replace(/\/+$/, "");
    const onlineAgents = agents
      .filter(
        (agent) =>
          agent.name &&
          agent.active &&
          (!workspace || !agent.project || folder(agent.project) === folder(workspace)),
      )
      .map((agent) => ({
        id: agent.name,
        label: agent.name,
        description:
          agent.personality ||
          agent.role_aliases?.filter(Boolean).join(" · ") ||
          (agent.agent_type && roleNameFromBundles(agent.agent_type, bundles)) ||
          "Online Kollab agent",
        type: "agent" as const,
        searchText: [
          agent.name,
          agent.identity,
          agent.agent_type,
          agent.agent_type && roleNameFromBundles(agent.agent_type, bundles),
          agent.personality,
          ...(agent.role_aliases ?? []),
        ]
          .filter(Boolean)
          .join(" "),
        status: agentStatus(agent.state),
        icon: "agent" as const,
      }));
    // agent@device is the address the hub routes across computers.
    const networkAgents = remoteAgents.map((agent) => {
      const handle = agent.handle || `${agent.name}@${agent.device}`;
      return {
        id: handle,
        label: handle,
        description: `On ${agent.device}`,
        type: "agent" as const,
        searchText: [handle, agent.name, agent.device].join(" "),
        status: agentStatus(agent.state),
        icon: "agent" as const,
      };
    });
    return [
      {
        id: "broadcast",
        label: "Broadcast",
        description: "Every agent in this project",
        type: "agent" as const,
        searchText: "broadcast project all everyone",
        icon: "broadcast" as const,
      },
      {
        id: "local-broadcast",
        label: "Local Broadcast",
        description: "Every agent on this computer",
        type: "agent" as const,
        searchText: "local broadcast computer all everyone",
        icon: "broadcast" as const,
      },
      {
        id: "global-broadcast",
        label: "Global Broadcast",
        description: "Every agent on every computer in your network",
        type: "agent" as const,
        searchText: "global broadcast network all everyone",
        icon: "broadcast" as const,
      },
      ...onlineAgents,
      ...networkAgents,
    ];
  }, [agents, remoteAgents, workspace, bundles]);

  return (
    <ComposerPrimitive.Unstable_TriggerPopoverRoot>
      <ComposerPrimitive.Root
        id={composerFormId}
        ref={composerFormRef}
        className="aui-composer-root group/composer relative flex min-w-0 flex-1 flex-col"
        data-mode={slotMode}
        onSubmit={handleComposerSubmit}
      >
        <ComposerPalette
          char="/"
          items={paletteItems}
          title="Commands"
          emptyMessage="No matching commands"
          emptyHint="Keep typing to refine the command search."
          isLoading={skillsLoading}
          onInserted={openPanelForItem}
        />
        {slashNotice && composerText.trimStart().startsWith("/") ? (
          <div role="status" className="bg-muted/50 text-muted-foreground flex items-center justify-between gap-3 px-3 py-2 text-xs">
            <span className="min-w-0">{slashNotice}</span>
            {(commandCatalogStatus === "fallback" || commandCatalogStatus === "unavailable") && onRetryCommands ? (
              <Button type="button" size="sm" variant="outline" onClick={onRetryCommands} className="pointer-coarse:min-h-11">
                Try Again
              </Button>
            ) : null}
          </div>
        ) : null}
        <ComposerPalette
          char="@"
          items={agentItems}
          title="Message an agent"
          emptyMessage="No online agents"
          emptyHint="Try @broadcast to reach every agent in this project."
        />
        {voiceAvailable && terminalVoice.error ? (
          <p role="alert" className="text-destructive px-2 text-xs">
            {terminalVoice.error}
          </p>
        ) : null}
        {busySubmitError ? (
          <p role="alert" className="text-destructive px-2 text-xs">
            {busySubmitError}
          </p>
        ) : null}
        {pendingApproval.length === 1 && (queuedForApproval || visibleApproval !== pendingApproval[0].id) ? (
          <section
            data-slot="pending-approval-dock"
            aria-label="Pending approval"
            className="bg-muted dark:bg-card mb-2 flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-lg px-3 py-2"
          >
            <div className="min-w-[11rem] flex-1 text-xs">
              <p className="font-medium text-foreground">
                Permission required: {permissionSummary(pendingApproval[0].args)}
              </p>
              {queuedForApproval ? (
                <p role="status" aria-live="polite" className="text-muted-foreground">
                  Answer the approval first, or tap Deny and Send.
                </p>
              ) : null}
            </div>
            <div className="flex shrink-0 gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!respondToPermission}
                onClick={() => { void answerAndSend("approve"); }}
                className="bg-background text-foreground hover:bg-background/80 dark:bg-secondary dark:hover:bg-secondary/80 pointer-coarse:min-h-11"
              >
                Allow once
              </Button>
              <Button
                type="button"
                size="sm"
                variant="destructive"
                disabled={!respondToPermission || (queuedForApproval && !queuedMessageHasContent)}
                onClick={() => { void answerAndSend("deny"); }}
                className="pointer-coarse:min-h-11"
              >
                {queuedForApproval ? "Deny and Send" : "Deny"}
              </Button>
            </div>
          </section>
        ) : null}
        <ComposerDock
          leading={ComposerLeading ? <ComposerLeading /> : null}
          attachmentsEnabled={attachmentsEnabled}
          draftRestoreSnapshot={draftRestoreSnapshot}
          onKeyDown={handleBusyEnter}
          placeholder={lock || (isMobile ? "Message…" : placeholder)}
          disabled={Boolean(lock)}
          notice={orphanTokenNotice ? (
            <p role="status" className="aui-composer-orphan-notice text-muted-foreground/90 px-1 text-xs leading-4">
              {orphanTokenNotice}
            </p>
          ) : null}
          voice={voiceAvailable ? <>
            {terminalVoice.on ? <VoiceStatus activity={terminalVoice.activity} /> : null}
            <VoiceRoomBar />
          </> : null}
        >
          <ComposerSlot
            voice={voiceAvailable ? voice : null}
            running={isRunning}
            permissionStop={permissionStop}
            onBeforeSend={sendFromComposer}
            onSteer={submitBusyMessage}
            onStop={stopRun}
            sendsNow={sendsNowAvailable}
          />
        </ComposerDock>
      </ComposerPrimitive.Root>
    </ComposerPrimitive.Unstable_TriggerPopoverRoot>
  );
};

/** One input, drop zone, and attachment row for solo chats and rooms. */
export function ComposerDock({
  leading, notice, voice, children, placeholder, label = "Message input",
  attachmentsEnabled, disabled = false, draftRestoreSnapshot = null, onKeyDown,
}: {
  leading?: ReactNode;
  notice?: ReactNode;
  voice?: ReactNode;
  children: ReactNode;
  placeholder: string;
  label?: string;
  attachmentsEnabled: boolean;
  disabled?: boolean;
  draftRestoreSnapshot?: { key: string | null; text: string } | null;
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void;
}) {
  const composerText = useAuiState((s) => s.composer.text);
  // Why a picture was not added, such as a photo that is too large for the phone (#2167).
  const [refusal, setRefusal] = useState<string | null>(null);
  useAuiEvent("composer.attachmentAddError", ({ reason, message }) => {
    if (reason === "adapter-error") setRefusal(message);
  });
  useAuiEvent("composer.attachmentAdd", () => setRefusal(null));
  useAuiEvent("composer.send", () => setRefusal(null));
  return (
    <div data-slot="aui_composer-dock" className="flex min-w-0 items-end gap-2 sm:gap-3">
      {leading}
      <ComposerPrimitive.AttachmentDropzone
        asChild
        disabled={!attachmentsEnabled}
      >
        <div
          data-slot="aui_composer-shell"
          className="flex w-full min-w-0 flex-1 flex-col gap-2 rounded-(--composer-radius) bg-(--composer-bg) focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),var(--composer-bg))] p-(--composer-padding) shadow-[0_4px_16px_-8px_rgba(0,0,0,0.08),0_1px_2px_rgba(0,0,0,0.04)] transition-[background-color,box-shadow] focus-within:shadow-[0_6px_24px_-8px_rgba(0,0,0,0.12),0_1px_2px_rgba(0,0,0,0.05)] data-[dragging=true]:bg-[color-mix(in_oklab,var(--color-accent)_50%,var(--color-background))] dark:shadow-none"
        >
          {notice}
          {refusal ? <p role="alert" className="text-destructive px-1 text-xs leading-4">{refusal}</p> : null}
          <ComposerAttachments draftRestoreSnapshot={draftRestoreSnapshot} />
          {voice}
          <div
            className="aui-composer-row flex items-end gap-1.5"
            onKeyDown={onKeyDown}
          >
            {attachmentsEnabled ? <ComposerAddAttachment /> : null}
            <ComposerPrimitive.Input
              placeholder={placeholder}
              disabled={disabled}
              className="aui-composer-input caret-primary placeholder:truncate placeholder:text-muted-foreground/80 max-h-32 min-h-9 min-w-0 flex-1 resize-none bg-transparent px-1 py-1.5 text-base leading-6 pointer-coarse:min-h-11 pointer-coarse:py-2.5 outline-none pointer-fine:text-sm"
              rows={1}
              // The box sizes itself to its placeholder too: an empty one stays one line, the placeholder clipped.
              maxRows={composerText ? undefined : 1}
              autoFocus
              enterKeyHint="send"
              aria-label={label}
              addAttachmentOnPaste={attachmentsEnabled}
            />
            {children}
          </div>
        </div>
      </ComposerPrimitive.AttachmentDropzone>
    </div>
  );
}

function extractPipeChoices(args?: string): string[] {
  const firstToken = args?.trim().split(/\s+/, 1)[0] ?? "";
  if (
    !firstToken ||
    firstToken.includes("<") ||
    firstToken.includes(">") ||
    !firstToken.includes("|")
  ) {
    return [];
  }
  const unwrapped = firstToken.replace(/^\[|\]$/g, "");
  const parts = unwrapped
    .split("|")
    .map((part) => part.trim())
    .filter((part) => /^[a-z0-9_-]+$/i.test(part));
  return parts.length >= 2 ? parts : [];
}

function prettyCommandName(name: string): string {
  const words = name
    .replace(/[-_]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  return words
    .map((word) => {
      const lower = word.toLowerCase();
      if (["api", "cli", "id", "mcp", "ui", "url"].includes(lower)) {
        return lower.toUpperCase();
      }
      return lower.charAt(0).toUpperCase() + lower.slice(1);
    })
    .join(" ") || name;
}

type ComposerSlotMode = "mic" | "send" | "listening" | "stop";

// The keys that send a message into the running turn at once (#1102).
const SEND_NOW_KEYS = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform)
  ? "⌘+Enter" : "Ctrl+Enter";

// One trailing button slot that morphs: stop while a run is going, send once
// there is something to send, otherwise the voice mic (a mic, or the
// pulsing listening button while the voice room is up) where the session offers it.
// `running` is the chat store's: the turn runs (#1451).
export const composerSlotMode = (
  composerEmpty: boolean,
  running: boolean,
  voice: VoiceMode | null,
  awaitingPermission = false,
): ComposerSlotMode => {
  // A room starting or stopping (or a /voice command run); hold the mic still through it
  // rather than flashing stop.
  if (voice?.pending) return voice.on ? "listening" : "mic";
  if (!composerEmpty || !voice) return "send";
  if (running || awaitingPermission) return "stop";
  return voice.on ? "listening" : "mic";
};

// The slot's buttons stack in one box. Each is hidden (scaled down, faded,
// visibility off so it leaves the tab order) until the composer root's
// data-mode names it; visibility flips at the end of the fade-out.
const SLOT_BUTTON =
  "absolute inset-0 size-9 pointer-coarse:size-11 rounded-full p-1 scale-50 opacity-0 invisible transition-all duration-200 ease-out motion-reduce:transition-none";
// The mic opens a feature, so it gets a hover card (MenuHoverCard) instead of a tooltip; this is the look
// TooltipIconButton gives the other slot buttons.
const MIC_BUTTON = "aui-button-icon p-1 active:scale-90";
const SLOT_SHOWS_MIC =
  "group-data-[mode=mic]/composer:scale-100 group-data-[mode=mic]/composer:opacity-100 group-data-[mode=mic]/composer:visible";
const SLOT_SHOWS_SEND =
  "group-data-[mode=send]/composer:scale-100 group-data-[mode=send]/composer:opacity-100 group-data-[mode=send]/composer:visible";
const SLOT_SHOWS_LISTENING =
  "group-data-[mode=listening]/composer:scale-100 group-data-[mode=listening]/composer:opacity-100 group-data-[mode=listening]/composer:visible";

// Mic loudness (0..1) at which each meter bar lights.
const VOICE_METER = [0.1, 0.3, 0.55, 0.8];

/** Voice mode at a glance: the mic level, what voice is doing, the last line. */
const VoiceStatus: FC<{ activity: VoiceActivity | null }> = ({ activity }) => {
  const level = activity?.level ?? 0;
  const line = activity?.heard ? `Heard “${activity.heard}”` : "";
  return (
    <div
      data-slot="aui_voice-status"
      className="flex min-w-0 items-center gap-2 px-1 text-xs text-muted-foreground"
    >
      <span className="flex h-3 shrink-0 items-end gap-0.5" aria-hidden>
        {VOICE_METER.map((at, index) => (
          <span
            key={at}
            className={cn(
              "w-0.5 rounded-sm bg-current transition-opacity duration-150",
              level >= at ? "opacity-100" : "opacity-25",
            )}
            style={{ height: `${(index + 1) * 25}%` }}
          />
        ))}
      </span>
      <span className="shrink-0 font-medium text-foreground capitalize">
        {activity?.stage ?? (activity ? "Connecting…" : "Voice ready")}
      </span>
      {line ? <span className="min-w-0 truncate">{line}</span> : null}
    </div>
  );
};

export function ComposerSend({ onBeforeSend, disabled, label = "Send message" }: {
  onBeforeSend?: (event: { preventDefault: () => void }) => void;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <ComposerPrimitive.Send asChild onClick={onBeforeSend} disabled={disabled}>
      <TooltipIconButton
        tooltip="Send Message"
        side="top"
        type="button"
        variant="default"
        className={cn(SLOT_BUTTON, SLOT_SHOWS_SEND)}
        aria-label={label}
      >
        <ArrowUpFilled className="size-5" />
      </TooltipIconButton>
    </ComposerPrimitive.Send>
  );
}

export function ComposerStop({ onStop, disabled, room = false }: {
  onStop: () => void;
  disabled?: boolean;
  room?: boolean;
}) {
  return (
    <TooltipIconButton
      tooltip={room ? "Stop Room Replies" : "Stop Generating"}
      side="top"
      type="button"
      variant="default"
      disabled={disabled}
      className={cn(SLOT_BUTTON, "scale-100 opacity-100 visible", !room && "!left-auto !right-1")}
      aria-label={room ? "Stop room replies" : "Stop generating"}
      onClick={() => onStop()}
    >
      <StopCircleFilled className="size-3.5 fill-current" />
    </TooltipIconButton>
  );
}

const ComposerSlot: FC<{
  voice: VoiceMode | null;
  running: boolean;
  permissionStop: { cancel: () => Promise<void>; cancelling: boolean; error: string | null } | null;
  onBeforeSend: (event: { preventDefault: () => void }) => void;
  onSteer: (event: { preventDefault: () => void }) => void;
  onStop: () => void;
  sendsNow: boolean;
}> = ({ voice, running, permissionStop, onBeforeSend, onSteer, onStop, sendsNow }) => {
  return (
    <div
      className={cn(
        "aui-composer-slot relative h-9 shrink-0 pointer-coarse:h-11",
        running || permissionStop ? "w-20 pointer-coarse:w-24" : "w-9 pointer-coarse:w-11",
      )}
    >
      {voice && (
        <>
          <MenuHoverCard card={MENU_CARDS.voiceStart} side="top">
            <Button
              type="button"
              size="icon"
              variant="default"
              disabled={voice.pending}
              onClick={voice.toggle}
              className={cn(MIC_BUTTON, SLOT_BUTTON, SLOT_SHOWS_MIC)}
              aria-label="Start voice mode"
            >
              <Microphone2Filled className="size-5" />
            </Button>
          </MenuHoverCard>
          <MenuHoverCard card={MENU_CARDS.voiceStop} side="top">
            <Button
              type="button"
              size="icon"
              variant="destructive"
              disabled={voice.pending}
              onClick={voice.toggle}
              className={cn(MIC_BUTTON, SLOT_BUTTON, SLOT_SHOWS_LISTENING)}
              aria-label="Stop listening"
            >
              <Microphone2Filled className="size-5 animate-pulse motion-reduce:animate-none" aria-hidden="true" />
            </Button>
          </MenuHoverCard>
        </>
      )}
      {running ? (
        <TooltipIconButton
          tooltip={sendsNow ? `Queue Message (${SEND_NOW_KEYS} Sends Now)` : "Queue Message"}
          side="top"
          type="button"
          variant="default"
          className={cn(SLOT_BUTTON, SLOT_SHOWS_SEND, "pointer-events-auto")}
          aria-label="Send message while generating"
          onClick={onSteer}
        >
          <ArrowUpFilled className="size-5" />
        </TooltipIconButton>
      ) : (
        <ComposerSend onBeforeSend={onBeforeSend} />
      )}
      {running ? (
        <ComposerStop onStop={onStop} />
      ) : permissionStop ? (
        <ComposerStop disabled={permissionStop.cancelling} onStop={() => { void permissionStop.cancel(); }} />
      ) : null}
      {permissionStop?.error ? (
        <span
          role="alert"
          className="absolute right-0 bottom-full mb-1 max-w-64 rounded-md bg-background px-2 py-1 text-left text-xs text-destructive shadow-md"
        >
          {permissionStop.error}
        </span>
      ) : null}
    </div>
  );
};

const MessageError: FC = () => {
  return (
    <MessagePrimitive.Error>
      <ErrorPrimitive.Root className="aui-message-error-root bg-destructive/10 text-destructive mt-2 rounded-md p-3 text-sm dark:text-red-200">
        <ErrorPrimitive.Message className="aui-message-error-message whitespace-pre-wrap wrap-break-word" />
      </ErrorPrimitive.Root>
    </MessagePrimitive.Error>
  );
};

const AssistantMessage: FC = () => {
  const {
    ToolFallback: ToolFallbackComponent = ToolFallback,
    ToolGroup,
    ReasoningGroup,
  } = useContext(ThreadComponentsContext);
  const rowId = useAuiState((s) => s.message.id);
  const turnId = useAuiState((s) => {
    const value = s.message.metadata.custom.chatTurnId;
    return typeof value === "string" ? value : undefined;
  });
  const rowStatus = useAuiState((s) => s.message.metadata.custom.chatRowStatus);
  const isEmptyReply = useAuiState((s) => {
    if (s.message.metadata.custom.chatRowKind !== "reply") return false;
    const parts = s.message.parts;
    if (parts.length === 0) return true;
    const part = parts[0];
    return parts.length === 1 && part?.type === "text" && part.text.trim() === "";
  });
  const partsPreview = chatStreamPartsPreviewFromCustom(
    useAuiState((s) => s.message.metadata.custom),
  );
  const hasActiveActivity = useAuiState((s) => hasActiveActivityPart(s.message.parts));

  const ACTION_BAR_PT = "pt-1.5";
  // Keep the action bar inside the contained root's paint box, then cancel its reserved space in flow.
  const ACTION_BAR_HEIGHT = `min-h-7.5 ${ACTION_BAR_PT}`;

  // Older-page tool reconciliation can update this row in place; keep its
  // geometry in normal layout so the viewport can preserve its id anchor.
  return (
    <MessagePrimitive.Root
      data-slot="aui_assistant-message-root"
      data-role="assistant"
      data-chat-row-id={rowId}
      data-chat-turn-id={turnId}
      className="fade-in slide-in-from-bottom-1 animate-in relative -mb-7.5 pb-7.5 duration-150"
    >
      <div
        data-slot="aui_assistant-message-content"
        data-has-active-activity={hasActiveActivity ? "true" : undefined}
        className="text-foreground px-2 leading-relaxed wrap-break-word pointer-fine:text-sm"
      >
        {isEmptyReply && rowStatus !== "running" && rowStatus !== "streaming" ? (
          <p data-slot="aui_empty-reply-notice" role="status" className="text-muted-foreground">
            {rowStatus === "cancelled" ? "Stopped before the agent answered." : "The model sent an empty reply."}
          </p>
        ) : null}
        <MessagePrimitive.GroupedParts
          groupBy={groupPartByType({
            reasoning: ["group-chainOfThought", "group-reasoning"],
            "tool-call": ["group-chainOfThought", "group-tool"],
            "standalone-tool-call": [],
          })}
        >
          {({ part, children }) => {
            switch (part.type) {
              case "group-chainOfThought":
                return <div data-slot="aui_chain-of-thought" className="mb-2 flex flex-col gap-1">{children}</div>;
              case "group-tool":
                if (ToolGroup) {
                  return <ToolGroup group={part}>{children}</ToolGroup>;
                }
                return (
                  <ToolGroupRoot variant="ghost">
                    <ToolGroupTrigger
                      count={part.indices.length}
                      indices={part.indices}
                      active={part.status.type === "running"}
                    />
                    <ToolGroupContent>{children}</ToolGroupContent>
                  </ToolGroupRoot>
                );
              case "group-reasoning": {
                if (ReasoningGroup) {
                  return (
                    <ReasoningGroup group={part}>{children}</ReasoningGroup>
                  );
                }
                const running = part.status.type === "running";
                return (
                  <ReasoningRoot streaming={running}>
                    <ReasoningTrigger active={running} />
                    <ReasoningContent aria-busy={running}>
                      <ReasoningText>{children}</ReasoningText>
                    </ReasoningContent>
                  </ReasoningRoot>
                );
              }
              case "text": {
                if (partsPreview) {
                  return (
                    <ChatStreamPartsPreview
                      key={`${partsPreview.row_id}:${partsPreview.output_revision}`}
                      marker={partsPreview}
                    />
                  );
                }
                const partPreview = chatStreamPartPreviewFromMetadata(part.providerMetadata);
                if (partPreview) {
                  return (
                    <ChatStreamPartPreview
                      key={`${partPreview.row_id}:${partPreview.part_index}:${partPreview.output_revision}`}
                      marker={partPreview}
                    />
                  );
                }
                const preview = chatStreamContentPreviewFromMetadata(part.providerMetadata, "text");
                const plainText = (text: string) => (
                  <TextMessagePartProvider text={text}>
                    <PluginTaggedText text={text} />
                  </TextMessagePartProvider>
                );
                const withNotice = (text: string) => {
                  const before = rowStatus === "failed" ? beforeProviderUnavailable(text) : null;
                  return before === null ? null : (
                    <>
                      {before ? plainText(before) : null}
                      <ProviderUnavailableNotice />
                    </>
                  );
                };
                const renderText = (text: string) => withNotice(text) ?? plainText(text);
                return preview && rowStatus === "streaming" ? (
                  <ChatStreamStreamingContent
                    marker={preview}
                    text={chatStreamTextFromMetadata(part.providerMetadata, part.text)}
                  >
                    {renderText}
                  </ChatStreamStreamingContent>
                ) : preview ? (
                  <ChatStreamContentPreview key={chatStreamContentIdentity(preview)} marker={preview}>
                    {renderText}
                  </ChatStreamContentPreview>
                ) : withNotice(part.text) ?? <PluginTaggedText text={part.text} />;
              }
              case "reasoning": {
                const preview = chatStreamContentPreviewFromMetadata(part.providerMetadata, "reasoning");
                const renderReasoning = (text: string) => (
                  <TextMessagePartProvider text={text}>
                    <Reasoning {...part} text={text} />
                  </TextMessagePartProvider>
                );
                return preview && rowStatus === "streaming" ? (
                  <ChatStreamStreamingContent
                    marker={preview}
                    text={chatStreamTextFromMetadata(part.providerMetadata, part.text)}
                  >
                    {renderReasoning}
                  </ChatStreamStreamingContent>
                ) : preview ? (
                  <ChatStreamContentPreview key={chatStreamContentIdentity(preview)} marker={preview}>
                    {renderReasoning}
                  </ChatStreamContentPreview>
                ) : <Reasoning {...part} />;
              }
              case "tool-call":
                return (
                  <div
                    className="contents"
                    data-chat-row-id={rowId}
                    data-chat-turn-id={turnId}
                    data-chat-tool-call-id={part.toolCallId}
                    data-chat-tool-name={part.toolName}
                  >
                    <PluginToolPart
                      part={part}
                      fallback={part.toolUI ?? <ToolFallbackComponent {...part} />}
                    />
                  </div>
                );
              case "image":
                return <AuthenticatedMessageImage {...part} />;
              case "data":
                return part.dataRendererUI;
              case "indicator":
                return <AssistantActivityIndicator hasActiveActivityPart={hasActiveActivity} />;
              default:
                return null;
            }
          }}
        </MessagePrimitive.GroupedParts>
        <MessageError />
      </div>

      <div
        data-slot="aui_assistant-message-footer"
        className={cn("ms-2 flex items-center", ACTION_BAR_HEIGHT)}
      >
        <AssistantActionBar />
      </div>
    </MessagePrimitive.Root>
  );
};

const AssistantActionBar: FC = () => {
  const canUseCompleteTextActions = useAuiState((s) => canExportChatStreamMarkdown(
    s.message.metadata.custom,
    s.message.parts,
  ));
  return (
    <ActionBarPrimitive.Root
      hideWhenRunning
      autohide="not-last"
      className="aui-assistant-action-bar-root text-muted-foreground/75 animate-in fade-in col-start-3 row-start-2 -ms-1 flex items-center gap-0.5 duration-200"
    >
      {canUseCompleteTextActions ? (
        <ActionBarPrimitive.Copy asChild>
          <TooltipIconButton tooltip="Copy" className="hover:text-foreground">
            <AuiIf condition={(s) => s.message.isCopied}>
              <TickCircleFilled className="text-highlight animate-in zoom-in-50 fade-in duration-200 ease-out" />
            </AuiIf>
            <AuiIf condition={(s) => !s.message.isCopied}>
              <CopyFilled className="animate-in zoom-in-75 fade-in duration-150" />
            </AuiIf>
          </TooltipIconButton>
        </ActionBarPrimitive.Copy>
      ) : null}
      <MessageTimingBadge />
      <ActionBarMorePrimitive.Root>
        <ActionBarMorePrimitive.Trigger asChild>
          <TooltipIconButton
            tooltip="More"
            className="hover:text-foreground data-[state=open]:bg-accent"
          >
            <MoreFilled />
          </TooltipIconButton>
        </ActionBarMorePrimitive.Trigger>
        <ActionBarMorePrimitive.Content
          side="bottom"
          align="start"
          sideOffset={6}
          className="aui-action-bar-more-content bg-popover text-popover-foreground data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=open]:animate-in data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 data-[state=closed]:animate-out data-[side=bottom]:slide-in-from-top-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 z-50 min-w-[8rem] overflow-hidden rounded-lg p-1 shadow-md"
        >
          {canUseCompleteTextActions ? (
            <ActionBarPrimitive.ExportMarkdown asChild>
              <ActionBarMorePrimitive.Item className="aui-action-bar-more-item hover:bg-accent hover:text-accent-foreground focus:bg-accent focus:text-accent-foreground flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-sm outline-none select-none">
                <ImportFilled className="size-4" />
                Export as Markdown
              </ActionBarMorePrimitive.Item>
            </ActionBarPrimitive.ExportMarkdown>
          ) : null}
        </ActionBarMorePrimitive.Content>
      </ActionBarMorePrimitive.Root>
    </ActionBarPrimitive.Root>
  );
};

/**
 * A user bubble's text: each [imageN] token becomes the thumbnail of the row's
 * Nth stored image (#1088) and opens the viewer at it. Without a stored copy
 * (an older row, or a picture the engine could not keep) the token stays text.
 * A live row carries its pictures as image parts, so there the tokens render
 * as nothing instead of duplicating the picture next to them.
 */
export const UserText: FC<{ text?: string; providerMetadata?: unknown }> = ({ text, providerMetadata }) => {
  const rowStatus = useAuiState((s) => s.message.metadata.custom.chatRowStatus);
  const partsPreview = chatStreamPartsPreviewFromCustom(
    useAuiState((s) => s.message.metadata.custom),
  );
  const hasActiveActivityPart = useAuiState((s) =>
    s.message.parts.some(
      (part) =>
        (part.type === "tool-call" &&
          (part.status?.type === "running" || part.result === undefined)) ||
        (part.type === "reasoning" && part.status?.type === "running"),
    ),
  );
  if (partsPreview) {
    return (
      <ChatStreamPartsPreview
        key={`${partsPreview.row_id}:${partsPreview.output_revision}`}
        marker={partsPreview}
      />
    );
  }
  const partPreview = chatStreamPartPreviewFromMetadata(providerMetadata);
  if (partPreview) {
    return (
      <ChatStreamPartPreview
        key={`${partPreview.row_id}:${partPreview.part_index}:${partPreview.output_revision}`}
        marker={partPreview}
      />
    );
  }
  const preview = chatStreamContentPreviewFromMetadata(providerMetadata, "text");
  if (preview && rowStatus === "streaming") {
    return (
      <ChatStreamStreamingContent
        marker={preview}
        text={chatStreamTextFromMetadata(providerMetadata, text ?? "")}
      >
        {(fullText) => <UserTextBody text={fullText} />}
      </ChatStreamStreamingContent>
    );
  }
  if (preview) {
    return (
      <ChatStreamContentPreview key={chatStreamContentIdentity(preview)} marker={preview}>
        {(fullText) => <UserTextBody text={fullText} />}
      </ChatStreamContentPreview>
    );
  }
  return <UserTextBody text={text} />;
};

const UserTextBody: FC<{ text?: string }> = ({ text }) => {
  const media = useAuiState(
    (s) => s.message.metadata?.custom?.media,
  ) as MediaEntry[] | undefined;
  const imageParts = useAuiState(
    (s) => s.message.parts.filter((part) => part.type === "image").length,
  );
  const openViewer = useMediaViewer();
  const sessionMedia = useSessionMedia();
  if (!text) return null;
  const segments = splitMediaSegments(text);
  return (
    <>
      {segments.map((segment, index) => {
        const resolved = resolveMediaSegment(segment, media);
        // Image parts already display successful slots. Keep a failed or
        // missing slot literal when the engine supplies its dense media list;
        // older live rows without that metadata still suppress token text.
        if (imageParts > 0 && segment.kind === "token" &&
            (!media?.length || resolved.kind === "thumb")) return null;
        if (resolved.kind === "text") {
          return (
            <span key={index} className="whitespace-pre-wrap">
              {resolved.text}
            </span>
          );
        }
        // Literal [imageN] text: the escaped form, or a slot whose picture
        // is missing or failed - it never requests a ref and never opens
        // the viewer (#1124 P2a).
        if (resolved.kind === "literal") {
          return (
            <span key={index} className="whitespace-pre-wrap">
              {resolved.text}
            </span>
          );
        }
        const { entry } = resolved;
        // The session list may lag behind a new message. Include valid refs
        // from this row so selection and navigation resolve by identity.
        const seenRefs = new Set<string>();
        const viewerItems = [...(sessionMedia ?? []), ...(media ?? [])].filter((item) => {
          if (!item.ref || item.failed || seenRefs.has(item.ref)) return false;
          seenRefs.add(item.ref);
          return true;
        });
        const viewerIndex = viewerItems.findIndex((item) => item.ref === entry.ref);
        return (
          <MediaThumb
            key={index}
            ref_={entry.ref}
            className="my-1 align-middle"
            onOpen={openViewer && viewerIndex >= 0 ? () => openViewer(viewerItems, viewerIndex) : undefined}
          />
        );
      })}
    </>
  );
};

export const UserMessage: FC = () => {
  const id = useAuiState((s) => s.message.id);
  const failed = useAuiState((s) => s.message.metadata.custom.chatRowStatus === "failed");
  // A failed row the page added itself never reached the daemon; a failed row from the stream did, and its turn failed.
  const sendFailed = useAuiState((s) => s.message.metadata.custom.chatRowStatus === "failed" && s.message.metadata.custom.chatRowLocal === true);
  const chat = useChatStore();
  const goalReply = chat.goalReplies[id];
  return (
    <MessagePrimitive.Root
      data-slot="aui_user-message-root"
      data-chat-row-id={id}
      className="fade-in slide-in-from-bottom-1 animate-in grid auto-rows-auto grid-cols-[minmax(72px,1fr)_auto] content-start gap-y-2 px-2 duration-150 [contain-intrinsic-size:auto_200px] [content-visibility:auto] [&:where(>*)]:col-start-2"
      data-role="user"
    >
      <UserMessageAttachments />

      <div className="aui-user-message-content-wrapper relative col-start-2 min-w-0">
        <div className="aui-user-message-content peer bg-secondary text-foreground rounded-md px-3.5 py-2 leading-relaxed whitespace-pre-wrap wrap-break-word empty:hidden pointer-fine:text-sm">
          <MessagePrimitive.Parts
            components={{ Text: UserText, Image: AuthenticatedMessageImage }}
          />
        </div>
        {sendFailed ? (
          <p data-slot="aui_user-send-failure" role="alert" className="text-destructive mt-1 text-xs">
            Send was not confirmed. Retry this draft to avoid a duplicate.
          </p>
        ) : failed ? (
          <p data-slot="aui_user-turn-failure" role="alert" className="text-destructive mt-1 text-xs">
            The agent hit an error on this message.
          </p>
        ) : null}
        {goalReply?.state === "pending" ? (
          <p data-slot="kollab_goal-reply" role="status" className="mt-1 text-xs text-muted-foreground">
            Goal is running…
          </p>
        ) : goalReply?.state === "uncertain" ? (
          <div data-slot="kollab_goal-reply" role="status" className="mt-1 text-xs text-muted-foreground">
            <p>Goal reply is unavailable or its admission could not be confirmed.</p>
            <Button
              type="button"
              variant="link"
              className="h-auto p-0 text-xs"
              aria-label="Check status"
              onClick={() => chat.checkGoalReply(id)}
            >
              Check status
            </Button>
          </div>
        ) : goalReply?.state === "complete" ? (
          <div
            data-slot="kollab_goal-reply"
            data-success={goalReply.success}
            role={goalReply.success ? "status" : "alert"}
            className={cn("mt-1 text-xs", goalReply.success ? "text-muted-foreground" : "text-destructive")}
          >
            {/* The /goal command's own reply: success means the command ran (a new goal is only started), not that the goal ended (#2232). */}
            {goalReply.success ? null : <p>Goal failed</p>}
            <p className="whitespace-pre-wrap">{goalReply.message}</p>
          </div>
        ) : goalReply?.state === "cancelled" ? (
          <p data-slot="kollab_goal-reply" role="status" className="mt-1 text-xs text-muted-foreground">
            Goal cancelled.
          </p>
        ) : null}
        <div className="aui-user-action-bar-wrapper absolute start-0 top-1/2 -translate-x-full -translate-y-1/2 pe-2 peer-empty:hidden rtl:translate-x-full">
          <UserActionBar />
        </div>
      </div>
    </MessagePrimitive.Root>
  );
};

const UserActionBar: FC = () => {
  const canCopy = useAuiState((s) => !messageHasRecoverableChatStreamPreview(
    s.message.metadata.custom,
    s.message.parts,
  ));
  return (
    <ActionBarPrimitive.Root
      hideWhenRunning
      autohide="not-last"
      className="aui-user-action-bar-root text-muted-foreground flex items-center gap-1"
    >
      {canCopy ? (
        <ActionBarPrimitive.Copy asChild>
          <TooltipIconButton tooltip="Copy" className="aui-user-action-copy">
            <AuiIf condition={(s) => s.message.isCopied}>
              <TickCircleFilled className="animate-in zoom-in-50 fade-in duration-200 ease-out" />
            </AuiIf>
            <AuiIf condition={(s) => !s.message.isCopied}>
              <CopyFilled className="animate-in zoom-in-75 fade-in duration-150" />
            </AuiIf>
          </TooltipIconButton>
        </ActionBarPrimitive.Copy>
      ) : null}
    </ActionBarPrimitive.Root>
  );
};
