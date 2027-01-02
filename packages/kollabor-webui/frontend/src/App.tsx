import { MetaballLoader } from "@/components/ui/metaball-loader";
import { compareBuildIdentity } from "./engine-version";
import { shouldShowUpdateNotice } from "./update-notice";
import { refreshesSessionData } from "./session-refresh-events";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AssistantRuntimeProvider } from "@assistant-ui/react";
import type { ReactNode } from "react";
import { ChatStoreProvider, LiveChatStore, useChatStore } from "./chat-store";
import { browserChatRowCache } from "./chat-row-cache";
import { useChatRuntime } from "./chat-runtime";
import { PermissionCancellationProvider } from "./permission-cancellation";
import { respondToPermission } from "./permission-respond";
import { visibleRecoveredPermissionPrompts } from "./permission-preview-state";
import { PermissionResponseContext, type PermissionArgs, type PermissionResult } from "./components/PermissionTool";
import { VoiceModeProvider } from "./voice-mode";
import { RefreshFilled, Setting4Filled, Routing2Filled } from "@aliimam/icons";
import { useRooms } from "./components/shell/agent-rooms";
import { Thread } from "./components/Thread";
import { ComposerKeeper, forgetComposerText } from "./components/assistant-ui/composer-keeper";
import { WebQueuePanelMount } from "./components/web-queue/WebQueuePanelMount";
import { TrajectoryView } from "./components/trajectory/TrajectoryView";

// Monaco and xterm are large: each view loads the first time it is opened, not with the main bundle.
const CodeEditorView = lazy(() =>
  import("./components/code/CodeEditorView").then((m) => ({ default: m.CodeEditorView })),
);
const TerminalView = lazy(() =>
  import("./components/terminal/TerminalView").then((m) => ({ default: m.TerminalView })),
);
const LearnDialog = lazy(() =>
  import("./components/learn/LearnDialog").then((m) => ({ default: m.LearnDialog })),
);
const GemStudio = lazy(() =>
  import("./components/gems/GemStudio").then((m) => ({ default: m.GemStudio })),
);
const RoomChat = lazy(() =>
  import("./components/shell/AgentRooms").then((m) => ({ default: m.RoomChat })),
);

function ViewLoading() {
  return (
    <div className="text-muted-foreground flex flex-1 items-center justify-center gap-2 text-xs">
      <MetaballLoader size={56} aria-hidden="true" />
      Loading
    </div>
  );
}
import { AppsDialog } from "@/components/apps/AppsDialog";
import { SupervisorAlertBanner } from "@/components/SupervisorAlertBanner";
import type { StreamEvent } from "@/supervisor-alerts";
import { knockNotice } from "@/knock-notice";
import { KnockCard } from "@/components/shell/KnockCard";
import { SpendLimitNotice } from "@/components/shell/SpendLimit";
import { knockCounts, requestKnocksOpen } from "@/knocks-card";
import { liveActivity, nextLiveActivity, NO_LIVE_ACTIVITY, threadActivityOf } from "@/components/gems/activity";
import { AvatarImageProvider, MascotAvatar } from "@/components/agents/Avatar";
import { GalleryView } from "@/components/media/gallery-view";
import { MediaImageProvider, MediaSessionProvider, MediaViewerProvider } from "@/components/media/media-view";
import { AgentLibrary } from "@/components/agents/AgentLibrary";
import { buildLaunchChoices, keepPick } from "@/components/agents/launch-choices";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { KollabLogo } from "@/components/icons/kollab-logo";
import { titleCase } from "@/components/panels/panel-model";
import type { Activity } from "@/components/gems/gem-face";

import {
  contextCompactionStatusTitle,
  isUrgentContextCompactionStatus,
  parseContextCompactionStatus,
  type ContextCompactionStatus,
} from "./context-compaction-status";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { networkOf, prepareRemoteOpen, targetsOn } from "@/components/shell/agent-network";
import {
  OFFLINE_WAKE_TIMEOUTS,
  claimOfflineWake,
  offlineWakeKey,
  publishOfflineSession,
  releaseOfflineWake,
  startOfflineWake,
  withOfflineWakeDeadline,
  type OfflineWakeRowState,
  type OfflineWakeTarget,
} from "@/components/shell/offline-wake";
import { AgentVersionNotice, agentVersionNotice, versionNoticeKey } from "@/components/shell/AgentVersionNotice";
import type { DaemonNoticeProps } from "@/components/code/DaemonNotice";
import { agentSettingsAreas, liveAgentOf, poolSeenBy } from "@/components/shell/live-agent";
import { PanelHost } from "@/components/panels/PanelHost";
import { HomeStart } from "@/components/shell/HomeStart";
import { WaiterChat } from "@/components/shell/WaiterChat";
import { panelHostMount } from "@/components/panels/panel-model";
import type {
  PanelIntent,
  PanelOpenRequest,
  SettingsTab,
} from "@/components/panels/panel-model";
import type { AgentSettingsTab } from "@/components/panels/AgentSettings";
import { SetupGuide } from "@/setup/SetupGuide";
import {
  STORAGE_KEY,
  WELCOME_GUIDE_DISMISSED_NOTICE,
  shouldAutoOpenGuide,
} from "@/setup/guide-model";
import { SessionPanel, type SessionView } from "@/components/shell/SessionPanel";
import { latestTodoBlock } from "@/utils/todo-list";
import { ShellHeader } from "@/components/shell/ShellHeader";
import { Button } from "@/components/ui/button";
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { MobileDrawerHandles } from "@/components/shell/MobileDrawerHandles";
import {
  engineApi,
  type EngineApi,
  type AgentBundleEntry,
  type AgentNetwork,
  type OfflineAgent,
  type AgentPoolEntry,
  type LiveAgent,
  type NetworkAgent,
  errorText,
  isAgentTooOld,
  type Loadout,
  type ModelChoice,
  type Profile,
  type Session,
} from "./api";
import { applyModelChoice, pickLabel, runningKey, stateAfterPick } from "@/components/shell/model-choice";
import { NoticeAction, NoticeBar } from "@/components/shell/NoticeBar";
import { setPluginHost, startPluginRuntime } from "@/plugins/loader";
import { pluginRegistry, usePlugins, type PluginsSnapshot } from "@/plugins/registry";
import {
  PluginModalHost,
  PluginNotices,
  PluginPage,
  PluginViewHost,
  pluginViewAvailable,
  pluginViewGone,
} from "@/plugins/surfaces";
import { useVoiceFace, VoiceRoomProvider } from "./voice/voice-room";
import { VoiceSetupContext, VoiceSetupRing } from "./voice/setup-ring";
import { VoiceSetup } from "./voice/voice-setup";
import { agentName, sessionHeading } from "@/utils/session-display";
import { reuseIfEqual } from "@/utils/state-snapshot";
import { createSessionRefreshGate } from "@/utils/session-refresh";
import { startBackgroundPoll } from "@/hooks/background-poll";
import { useCommandCatalog } from "@/hooks/use-command-catalog";
import { useHiddenAgents } from "@/hooks/use-hidden-agents";
import { useSidebarOrder } from "@/hooks/use-sidebar-order";
import { useSharedDock } from "@/hooks/use-shared-dock";
import { useRoleBundles } from "@/hooks/use-role-bundles";
import { chatToRestore } from "@/restore-chat";
import { useRosters } from "@/hooks/use-rosters";
import { createRequestPick, createWithPick, needsFallbackApply, pickNotTaken, resolveStartChoice } from "@/components/shell/pick-start";
import { startingChoice } from "@/components/shell/starting-choice";
import { providerReady } from "@/provider-readiness";
import { WhatsNewPage } from "@/components/updates/WhatsNewPage";
import { FileLinksContext, useFileLinks } from "@/components/code/file-links";
import { navigateToLearn } from "@/learn/navigation";
import { inPhoneApp, inStoreDemo, navigateToWhatsNew, pagePath, readMainPageRoute } from "@/utils/page-route";
import { loadCanonicalWhatsNew } from "@/learn/changelog";
import { WhatsNewDialog } from "@/whats-new/WhatsNewDialog";
import { answerBackButton } from "@/phonelink/android-back";
import { PhoneAppSecurityBoundary } from "@/phonelink/BiometricLock";
import {
  decideWhatsNew,
  recordWhatsNewSeen,
  readWhatsNewSeenRaw,
  type DialogRelease,
} from "@/whats-new/whats-new-model";

function waitForRetry(signal: AbortSignal, delayMs: number, timerRef: { current: number | null }) {
  return new Promise<void>((resolve) => {
    const finish = () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      signal.removeEventListener("abort", finish);
      resolve();
    };
    timerRef.current = window.setTimeout(finish, delayMs);
    signal.addEventListener("abort", finish, { once: true });
  });
}

const api = engineApi;

/** True while this browser has no engaged guided-setup record: a first run,
 * or a record stuck at an undismissed welcome (older builds wrote that on
 * mount, so their owners never saw the auto-open either). */
const noGuideYet = () => {
  try {
    return shouldAutoOpenGuide(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return false;
  }
};

/** Keep context counts compact without rounding up the amount used. */
function formatContextTokens(value: number): string {
  return value < 1_000 ? String(Math.trunc(value)) : `${Math.trunc(value / 100) / 10}k`;
}

/** Harness cost, same rule as the terminal status bar (`_fmt_cost` in core_widgets.py). */
function formatCost(cost: { amount?: string | number; currency?: string }): string {
  const amount = Number(cost.amount);
  if (cost.currency !== "USD" || !Number.isFinite(amount)) return `${cost.amount} ${cost.currency ?? ""}`.trim();
  if (amount < 0.01) return "$0.00";
  return amount < 100 ? `$${amount.toFixed(2)}` : `$${amount.toFixed(0)}`;
}

// One session's chat (#1451): its store, the assistant-ui runtime over the store,
// and the permission and voice contexts the chat reads. App keys it by session,
// so a switch starts a new store and thread; the page stays mounted.
function ChatSession({ api: engine, sessionId, onOutdated, children }: {
  api: EngineApi;
  sessionId: string;
  /** Called when the chat stream finds the agent predates it (426) or recovers, so the page names the way out. */
  onOutdated?: (sessionId: string, outdated: boolean) => void;
  children: ReactNode;
}) {
  const [store] = useState(() => new LiveChatStore(engine, sessionId, { cache: browserChatRowCache }));
  useEffect(() => {
    store.start();
    return () => store.dispose();
  }, [store]);
  useEffect(() => {
    if (!onOutdated) return;
    const report = () => onOutdated(sessionId, store.connection === "outdated");
    report();
    return store.subscribe(report);
  }, [store, sessionId, onOutdated]);
  return (
    <ChatStoreProvider store={store}>
      <ChatRuntime api={engine} sessionId={sessionId} store={store}>{children}</ChatRuntime>
    </ChatStoreProvider>
  );
}

function ChatRuntime({ api: engine, sessionId, store, children }: {
  api: EngineApi;
  sessionId: string;
  store: LiveChatStore;
  children: ReactNode;
}) {
  const runtime = useChatRuntime(store);
  const chat = useChatStore();
  const respond = useCallback(
    (toolCallId: string, args: PermissionArgs, result: PermissionResult) =>
      respondToPermission({
        api: engine,
        sessionId,
        toolCallId,
        args,
        answer: result,
        rows: () => store.rows,
        recoveredPrompts: () => visibleRecoveredPermissionPrompts(store.rows, sessionId),
      }),
    [engine, sessionId, store],
  );
  const sendCommand = useCallback((text: string, inputId: string) => chat.send({ id: inputId, text }), [chat.send]);
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <PermissionResponseContext.Provider value={respond}>
        <PermissionCancellationProvider api={engine} sessionId={sessionId} store={store}>
          <VoiceModeProvider api={engine} sessionId={sessionId} running={chat.running} store={store} sendCommand={sendCommand}>
            {children}
          </VoiceModeProvider>
        </PermissionCancellationProvider>
      </PermissionResponseContext.Provider>
    </AssistantRuntimeProvider>
  );
}

function SessionControlsButton({ onClick }: { onClick: () => void }) {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      aria-label="Session Controls"
      className="h-8 shrink-0 gap-1.5 px-2 pointer-coarse:min-h-11"
      onClick={onClick}
    >
      <Setting4Filled className="size-4" />
      Session
    </Button>
  );
}

/** The view a chat shows. Code Editor, Git and Terminal need its folder and a plugin tab its plugin; without them it is Chat. */
function shownView(view: SessionView, hasFolder: boolean, plugins: PluginsSnapshot): SessionView {
  const missing = view.startsWith("plugin:")
    ? !pluginViewAvailable(plugins, view, hasFolder)
    : !hasFolder && (view === "code" || view === "git" || view === "terminal");
  return missing ? "chat" : view;
}

function SessionViews({ session, shown, setView, refreshSignal, agentIsCurrent, daemonNotice }: {
  session: Session;
  shown: SessionView;
  setView: (view: SessionView) => void;
  refreshSignal: number;
  agentIsCurrent: boolean;
  daemonNotice: DaemonNoticeProps;
}) {
  const workspace = session.workspace ?? "";
  const [visited, setVisited] = useState({ editor: false, terminal: false });
  useEffect(() => {
    // Code and Git are one editor (same tabs and panes) with a different sidebar
    const key = shown === "code" || shown === "git" ? "editor" : shown === "terminal" ? "terminal" : null;
    if (key) setVisited((seen) => (seen[key] ? seen : { ...seen, [key]: true }));
  }, [shown]);
  // Ctrl+` opens the terminal, and a second press goes back to Chat.
  useEffect(() => {
    if (!workspace) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey && !event.metaKey && !event.altKey && event.key === "`") {
        event.preventDefault();
        setView(shown === "terminal" ? "chat" : "terminal");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [workspace, shown, setView]);
  return <>
    {shown === "trajectory" ? (
      <TrajectoryView api={api} sessionId={session.session_id} refreshSignal={refreshSignal} />
    ) : shown === "gallery" ? (
      <GalleryView api={api} sessionId={session.session_id} />
    ) : shown.startsWith("plugin:") ? (
      <PluginViewHost viewKey={shown} session={session} />
    ) : null}
    {/* Opened once, then kept mounted and hidden, so open files and shells survive a switch to Chat. */}
    {workspace && visited.editor ? (
      <div className={shown === "code" || shown === "git" ? "flex min-h-0 flex-1 flex-col" : "hidden"}>
        <Suspense fallback={<ViewLoading />}>
          <CodeEditorView
            key={`${session.device ?? ""}:${workspace}`}
            sessionId={session.session_id}
            device={session.device ?? ""}
            workspace={workspace}
            active={shown === "code" || shown === "git"}
            agentIsCurrent={agentIsCurrent}
            daemonNotice={daemonNotice}
            mode={shown === "git" ? "git" : "code"} />
        </Suspense>
      </div>
    ) : null}
    {workspace && visited.terminal ? (
      <div className={shown === "terminal" ? "flex min-h-0 flex-1 flex-col" : "hidden"}>
        <Suspense fallback={<ViewLoading />}>
          <TerminalView
            key={`${session.session_id}:${session.device ?? ""}:${workspace}`}
            sessionId={session.session_id}
            device={session.device ?? ""}
            workspace={workspace}
            pollingEnabled={shown === "terminal"}
            agentIsCurrent={agentIsCurrent}
            daemonNotice={daemonNotice}
          />
        </Suspense>
      </div>
    ) : null}
  </>;
}

function RuntimeShell({
  session,
  profiles,
  agents,
  liveAgents,
  remoteAgents,
  agentIsCurrent,
  daemonNotice,
  onSessionUpdated,
  onOpenSettings,
  onOpenWelcome,
  onHistoryCleared,
  onActivity,
  eventActivity,
  onOpenProperties,
  refreshSignal,
  supervisorEvents,
  view,
  onViewChange: setView,
  locked,
  composerNotice,
  knocks,
}: {
  session: Session;
  profiles: Profile[];
  agents: AgentPoolEntry[];
  /** Every running agent, one per process: the chat reads its own by its instance, never by name. */
  liveAgents: LiveAgent[];
  agentIsCurrent: boolean;
  daemonNotice: DaemonNoticeProps;
  /** Agents on the network's other computers (GET /sessions `network.remote`). */
  remoteAgents: NetworkAgent[];
  onSessionUpdated: (session: Session) => void;
  onOpenSettings: (request?: PanelOpenRequest) => void;
  onOpenWelcome: () => void;
  /** Refreshes what a Clear changes outside the chat (the session list, the trajectory); the chat's stream brings the rows. */
  onHistoryCleared: () => Promise<void>;
  /** Reports what this session's gem should act out in the sidebar. */
  onActivity: (activity: Activity | null) => void;
  /** What a turn this page did not start is doing, from the session's event stream. */
  eventActivity: Activity | null;
  /** This session's Properties (its gem, double-clicked). */
  onOpenProperties: () => void;
  refreshSignal: number;
  supervisorEvents: StreamEvent[];
  /** Held by App so a switch of chats keeps the open view. */
  view: SessionView;
  onViewChange: (view: SessionView) => void;
  /** Why the composer is closed while another chat starts or loads; empty when open. */
  locked: string;
  /** Shown just above the composer, or atop the pane when another view is open (#3037). */
  composerNotice?: ReactNode;
  /** What rings and was missed on this chat's folder's device, for the session panel's Knocks row (#3075). */
  knocks?: { ringing: number; missed: number } | null;
}) {
  // The chat's store (ChatSession above this component): rows, inputs and the running state.
  const store = useChatStore();
  const [status, setStatus] = useState<string | null>(null);
  const [panelSheetOpen, setPanelSheetOpen] = useState(false);
  const [spendOpenSignal, setSpendOpenSignal] = useState(0);
  const workspace = session.workspace ?? "";
  const roleBundles = useRoleBundles(api, workspace, !session.device);
  const plugins = usePlugins();
  const shown = shownView(view, Boolean(workspace), plugins);
  // A plugin tab that is gone for good (plugin off or failed) moves the chat to Chat, so Chat is the tab marked.
  const viewGone = pluginViewGone(plugins, view);
  useEffect(() => {
    if (viewGone) setView("chat");
  }, [viewGone, setView]);
  const fileLinks = useFileLinks({
    sessionId: session.session_id, workspace, running: store.running, onShow: () => setView("code"),
  });
  // An agent on another computer reads @names in that computer's mesh.
  // The #158 signature also narrows by network/workspace once rows carry them;
  // rows without those fields (pre-aggregate engines) ignore the filters.
  const targets = useMemo(
    () =>
      session.device
        ? targetsOn(session.device, remoteAgents, session.network, session.workspace ?? undefined)
        : { agents: poolSeenBy(agents, liveAgents, session), remote: remoteAgents },
    // The chat's own fields, not `session`: its object is new on every poll.
    [session.device, agents, liveAgents, remoteAgents, session.network, session.workspace, session.identity, session.instance],
  );
  const profile = profiles.find((item) => item.name === session.profile);
  const sessionLabel = sessionHeading(
    session,
    targets.agents.find((agent) => agent.name === session.identity)?.display_name,
  );
  const setSpendLimit = async (limitUsd: number | null) =>
    onSessionUpdated({ ...session, spend_limit: await api.setSpendLimit(session.session_id, limitUsd) });
  const notices = session.spend_limit?.paused ? (
    <div className="flex flex-col gap-1">
      {composerNotice}
      <SpendLimitNotice
        spend={session.spend_limit}
        agent={sessionLabel}
        onRaise={() => setSpendOpenSignal((signal) => signal + 1)}
        onChange={setSpendLimit}
      />
    </div>
  ) : composerNotice;
  // The agent's latest todo list, for the card under the session panel: the last block of the agent's own text.
  const todo = useMemo(() => latestTodoBlock(store.rows), [store.rows]);
  const { status: commandCatalogStatus, commands, retry: retryCommands } = useCommandCatalog(api, session.session_id, store.connection);
  const talks = useVoiceFace();
  // The voice goes on after the text is done: until it ends the agent is talking.
  const activity = talks === "speaking" ? talks
    : threadActivityOf(store.rows, store.inputs, store.running, store.connection === "failed") ?? eventActivity ?? talks;
  const usageLabel = session.harness && session.acp_usage?.size !== undefined
    ? `${formatContextTokens(session.acp_usage.used ?? 0)}/${formatContextTokens(session.acp_usage.size)} Tokens${session.acp_usage.cost?.amount !== undefined ? ` · ${formatCost(session.acp_usage.cost)}` : ""}`
    : null;

  useEffect(() => onActivity(activity), [activity, onActivity]);
  useEffect(() => () => onActivity(null), [onActivity]);

  return (
    <MediaSessionProvider api={api} sessionId={session.session_id}>
    <>
      <ComposerKeeper sessionId={session.session_id} />
      {/* Below the shared sidebar breakpoint the sidebar and the session panel are sheets. */}
      <ShellHeader className="bg-background flex min-h-12 shrink-0 items-center gap-2 px-3 py-1.5 lg:hidden">
        <SidebarTrigger className="-ml-1 shrink-0" />
        <span className="min-w-0 flex-1 break-words text-sm font-semibold tracking-tight" aria-label={sessionLabel}>
          {sessionLabel}
        </span>
        <VoiceSetupRing className="shrink-0 pointer-coarse:size-11" />
        <SessionControlsButton onClick={() => setPanelSheetOpen(true)} />
      </ShellHeader>
      <div data-slot="session-background" className="flex min-h-0 flex-1 dark:bg-black">
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {session.harness && Boolean(session.acp_plan?.entries?.length) && (
            <details className="bg-muted/30 px-3 py-2 text-xs">
              <summary className="cursor-pointer font-medium">Harness Plan</summary>
              <ol className="mt-2 space-y-1">
                {session.acp_plan?.entries?.map((entry, index) => (
                  <li key={index} className="flex gap-2">
                    <span className="text-muted-foreground shrink-0">{entry.status}</span>
                    <span className="min-w-0 break-words">{entry.content}</span>
                  </li>
                ))}
              </ol>
            </details>
          )}
          <SupervisorAlertBanner events={supervisorEvents} />
          {notices && shown !== "chat" ? <div className="px-3 pt-2">{notices}</div> : null}
          <div className="flex min-h-0 flex-1 flex-col">
            {shown === "chat" ? (
              <FileLinksContext.Provider value={fileLinks}>
              <Thread
                agents={targets.agents}
                bundles={roleBundles}
                commands={commands}
                commandCatalogStatus={commandCatalogStatus}
                onRetryCommands={retryCommands}
                onOpenPanel={onOpenSettings}
                onOpenWelcome={onOpenWelcome}
                attachmentsEnabled={
                  session.supports_vision ?? profile?.supports_vision ?? true
                }
                identity={session.identity}
                sessionId={session.session_id}
                activity={activity}
                onOpenGem={onOpenProperties}
                remoteAgents={targets.remote}
                workspace={session.workspace ?? ""}
                device={session.device ?? ""}
                locked={locked}

                composerNotice={notices}
                queuePanel={<WebQueuePanelMount />}
              />
              </FileLinksContext.Provider>
            ) : null}
            <SessionViews session={session} refreshSignal={refreshSignal} shown={shown} setView={setView}
              agentIsCurrent={agentIsCurrent} daemonNotice={daemonNotice} />
          </div>
        </div>
        <SessionPanel
          api={api}
          session={session}
          refreshSignal={refreshSignal}
          profiles={profiles}
          pool={targets.agents}
          usage={usageLabel}
          status={status}
          onStatus={setStatus}
          onSessionUpdated={onSessionUpdated}
          onOpenSettings={() => onOpenSettings()}
          onManageProviders={() => onOpenSettings({ tab: "providers" })}
          onHistoryCleared={onHistoryCleared}
          todo={todo}
          view={view}
          onViewChange={setView}
          sheetOpen={panelSheetOpen}
          onSheetOpenChange={setPanelSheetOpen}
          knocks={knocks}
          onSpendLimit={setSpendLimit}
          spendOpenSignal={spendOpenSignal}
        />
        <MobileDrawerHandles sessionOpen={panelSheetOpen} onSessionOpenChange={setPanelSheetOpen} />
      </div>
    </>
    </MediaSessionProvider>
  );
}

type DesktopUpdateProgress = {
  stage: "checking" | "downloading" | "verifying" | "installing" | "restarting" | "failed" | "cancelled";
  error?: string | null;
};

const desktopUpdateStageText: Record<Exclude<DesktopUpdateProgress["stage"], "failed">, string> = {
  checking: "Checking for an update…",
  downloading: "Downloading update… Kollab will restart, and agents it started will stop.",
  verifying: "Verifying update… Kollab will restart, and agents it started will stop.",
  installing: "Installing update… Kollab will restart, and agents it started will stop.",
  restarting: "Restarting Kollab… Agents it started have stopped.",
  cancelled: "",
};

export default function App({ contained = false }: { contained?: boolean } = {}) {
  useEffect(() => {
    if (!window.visualViewport) return;
    const viewport = window.visualViewport;
    const syncHeight = () => {
      document.documentElement.style.setProperty("--visual-viewport-height", `${viewport.height}px`);
      document.documentElement.style.setProperty("--visual-viewport-offset-top", `${viewport.offsetTop}px`);
    };
    syncHeight();
    viewport.addEventListener("resize", syncHeight);
    viewport.addEventListener("scroll", syncHeight);
    return () => {
      viewport.removeEventListener("resize", syncHeight);
      viewport.removeEventListener("scroll", syncHeight);
      document.documentElement.style.removeProperty("--visual-viewport-height");
      document.documentElement.style.removeProperty("--visual-viewport-offset-top");
    };
  }, []);
  const [pageRoute, setPageRoute] = useState(() => readMainPageRoute(window.location));
  const learnRoute = pageRoute.kind === "learn" ? pageRoute.learn : null;
  const whatsNewActive = pageRoute.kind === "whats-new";
  const pluginPage = pageRoute.kind === "plugin" ? pageRoute : null;
  const pageOpen = pageRoute.kind !== "chat";
  const previousPageOpenRef = useRef(pageOpen);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profilesLoaded, setProfilesLoaded] = useState(false);
  const [loadouts, setLoadouts] = useState<Loadout[]>([]);
  const [agents, setAgents] = useState<AgentPoolEntry[]>([]);
  const [liveAgents, setLiveAgents] = useState<LiveAgent[]>([]);
  // kollabor.updates.restart_agents, as GET /agents last said it.
  const [restartAgents, setRestartAgents] = useState(false);
  // What New Session can start in the chosen folder: every folder has its own hub, so a
  // gem running elsewhere is free here. `agents` stays the whole computer's live state.
  const [launchPool, setLaunchPool] = useState<AgentPoolEntry[]>([]);
  const [network, setNetwork] = useState<AgentNetwork>({ device: "", remote: [] });
  const [offline, setOffline] = useState<OfflineAgent[]>([]);
  const hiddenAgents = useHiddenAgents(api);
  const sidebarOrder = useSidebarOrder(api);
  const [bundles, setBundles] = useState<AgentBundleEntry[]>([]);
  const [bundlesWorkspace, setBundlesWorkspace] = useState<string | null>(null);
  const [selectedProfile, setSelectedProfile] = useState("default");
  // New Session's model and effort, picked with the profile; empty is the profile's own.
  const [selectedPick, setSelectedPick] = useState<Pick<ModelChoice, "provider" | "model" | "effort">>({
    provider: "",
    model: "",
    effort: "",
  });
  // A model picked by hand. Until then New Session follows the default loadout of the folder it starts in (#957).
  const pickedByHandRef = useRef(false);
  // The folder (the Workspace field's value, "" for the engine's own) the providers and the form's starting model were
  // read for; null while the page has no answer.
  const [startedFor, setStartedFor] = useState<string | null>(null);
  // Why the chosen folder's providers could not be read. Apart from `error`, which says why a session did not start.
  const [folderError, setFolderError] = useState<string | null>(null);
  const [selectedIdentity, setSelectedIdentity] = useState("");
  const [workspacePath, setWorkspacePath] = useState("");
  const workspacePathRef = useRef(workspacePath);
  workspacePathRef.current = workspacePath;
  const [studioOpen, setStudioOpen] = useState(false);
  const [appsOpen, setAppsOpen] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(false);
  const [agentLibraryInitialTab, setAgentLibraryInitialTab] = useState<"rosters" | "teams">("rosters");
  const [setupGuideOpen, setSetupGuideOpen] = useState(false);
  const [firstRun] = useState(noGuideYet);
  const [whatsNewDialogOpen, setWhatsNewDialogOpen] = useState(false);
  const [whatsNewRelease, setWhatsNewRelease] = useState<DialogRelease | null>(null);
  const [welcomeGuideNotice, setWelcomeGuideNotice] = useState(false);
  const handleSetupGuideOpenChange = useCallback((open: boolean) => {
    setSetupGuideOpen(open);
    if (open || !firstRun) return;
    recordWhatsNewSeen(__APP_VERSION__);
  }, [firstRun]);
  const openWelcomeGuide = useCallback(() => {
    setWelcomeGuideNotice(false);
    setSetupGuideOpen(true);
  }, []);
  // Settings (PanelHost): one open state for the sidebar button, the toolbar
  // button and the composer's /config-style commands.
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [sidebarSettingsHost, setSidebarSettingsHost] = useState<HTMLDivElement | null>(null);
  const [settingsMode, setSettingsMode] = useState<"app" | "agent">("app");
  const [agentSettingsTab, setAgentSettingsTab] = useState<AgentSettingsTab>("session");
  const [agentSettingsFor, setAgentSettingsFor] = useState<string | null>(null);
  const [agentSettingsTarget, setAgentSettingsTarget] = useState<Session | null>(null);
  const [appSettingsTarget, setAppSettingsTarget] = useState<Session | null>(null);

  useEffect(() => {
    const syncPageRoute = () => {
      const nextRoute = readMainPageRoute(window.location);
      setPageRoute(nextRoute);
      if (nextRoute.kind !== "chat") {
        setStudioOpen(false);
        setAppsOpen(false);
        setAgentsOpen(false);
        setSetupGuideOpen(false);
        setSettingsOpen(false);
      }
    };
    window.addEventListener("popstate", syncPageRoute);
    return () => window.removeEventListener("popstate", syncPageRoute);
  }, []);

  useEffect(() => {
    const leavingPage = previousPageOpenRef.current && !pageOpen;
    previousPageOpenRef.current = pageOpen;
    if (leavingPage) {
      window.requestAnimationFrame(() => document.getElementById("app-main-pane")?.focus());
    }
  }, [pageOpen]);

  const { sync: syncDock, dock: sharedDock } = useSharedDock(api);
  const rooms = useRooms(api, sharedDock);
  const { setId: selectRoomId } = rooms;
  const returnToChat = useCallback(() => {
    selectRoomId(undefined);
    if (readMainPageRoute(window.location).kind === "chat") return;
    window.history.pushState(null, "", pagePath("/", window.location.pathname));
    setPageRoute({ kind: "chat" });
  }, [selectRoomId]);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("session");
  const [settingsIntent, setSettingsIntent] = useState<{
    action: PanelIntent;
    nonce: number;
  } | null>(null);
  const [settingsJump, setSettingsJump] = useState(0);
  const intentNonceRef = useRef(0);
  // The Type a new session runs, shown in New Session. Until the user picks
  // one it is the agent's own bundle: the hub moves an unpinned gem onto it
  // (plugins/hub/plugin.py, "Reconcile agent bundle to hub role"), so showing
  // "default" there was false.
  const [pickedBundle, setPickedBundle] = useState<string | null>(null);
  // Everyone the chosen folder can start: its own list, then the other rosters' personas.
  const { library } = useRosters(api, workspacePath.trim());
  const launchChoices = useMemo(() => buildLaunchChoices(launchPool, library), [launchPool, library]);
  const pickedAgent = launchChoices.find((choice) => choice.ref === selectedIdentity);
  const gemBundle = pickedAgent?.bundle;
  // A Type picked in one folder may not exist in the next (a project-local agent).
  const offered = (name?: string | null): name is string =>
    Boolean(name) && (name === "default" || bundles.some((bundle) => bundle.name === name));
  const selectedBundle =
    (offered(pickedBundle) ? pickedBundle : null) ?? (offered(gemBundle) ? gemBundle : "default");
  // What New Session will use, for the empty state's greeting.
  const nextGem = pickedAgent;
  const selectedModelLabel =
    [
      selectedPick.model || profiles.find((profile) => profile.name === selectedProfile)?.model || selectedProfile,
      selectedPick.effort,
    ]
      .filter(Boolean)
      .join(" · ") || "default";
  const [activeId, setActiveId] = useState<string | null>(null);
  const activeIdRef = useRef(activeId);
  activeIdRef.current = activeId;
  const [busy, setBusy] = useState(true);
  const [busyMessage, setBusyMessage] = useState("Connecting to kollab…");
  const [error, setError] = useState<string | null>(null);
  // New Session started this chat, but the model picked for it did not apply: it runs another one (#956).
  const [pickFailure, setPickFailure] = useState<{
    sessionId: string;
    pick: ModelChoice;
    reason: string;
    /** What the chat ran when the notice was raised (`runningKey`): the notice describes that. */
    ran: string;
    retrying: boolean;
    /** Whether a retry that applies keeps the pick: true only for a pick the user made by hand (#2312). */
    remember: boolean;
  } | null>(null);
  const [creationError, setCreationError] = useState<string | null>(null);
  // The sidebar row being opened, and why it could not be: a failed open keeps
  // the chat that was open, so the reason shows under the row clicked.
  const [opening, setOpening] = useState<{ id: string; error?: string } | null>(null);
  const [offlineWakeStates, setOfflineWakeStates] = useState<Record<string, OfflineWakeRowState>>({});
  const offlineWakeStatesRef = useRef<Record<string, OfflineWakeRowState>>({});
  const offlineWakeInFlightRef = useRef(new Set<string>());
  const updateOfflineWakeState = useCallback((key: string, state?: OfflineWakeRowState) => {
    const next = { ...offlineWakeStatesRef.current };
    if (state) next[key] = state;
    else delete next[key];
    offlineWakeStatesRef.current = next;
    setOfflineWakeStates(next);
  }, []);

  const [refreshSignal, setRefreshSignal] = useState(0);
  const [supervisorEvents, setSupervisorEvents] = useState<StreamEvent[]>([]);
  const [sessionView, setSessionView] = useState<SessionView>("chat");
  const [activeActivity, setActiveActivity] = useState<Activity | null>(null);
  // Folded from the open session's events, so a hub-driven turn still animates.
  const eventActivityRef = useRef(NO_LIVE_ACTIVITY);
  const eventStreamOpenedRef = useRef(false);
  const [eventActivity, setEventActivity] = useState<Activity | null>(null);

  const [contextCompactionStatus, setContextCompactionStatus] =
    useState<ContextCompactionStatus | null>(null);
  const activeSession = useMemo(
    () => sessions.find((session) => session.session_id === activeId),
    [activeId, sessions],
  );
  // Where the Settings host lives: a live session, the halt waiter, or sessionless setup.
  const hostMount = panelHostMount(activeSession, settingsOpen, api.haltFolder);
  const host = {
    ...hostMount,
    key: `${hostMount.key}-${settingsMode === "agent" ? agentSettingsFor ?? activeId ?? "active" : appSettingsTarget?.session_id ?? "app"}`,
  };
  const operationRef = useRef(0);
  // True once a chat is open or being opened, by the person or by the restore on load: the
  // restore never switches away from it, even when startup runs again (a saved edit's Fast Refresh).
  const openedRef = useRef(false);
  const refreshSignalRef = useRef(0);

  // Appearance's Get More opens Apps, where installed characters come from (#2631). Apps belongs to a chat, so
  // only an open chat answers: the event is cancelled when Apps can open, and `detail.check` only asks.
  useEffect(() => {
    if (!activeSession) return;
    const openApps = (event: Event) => {
      event.preventDefault();
      if ((event as CustomEvent<{ check?: boolean }>).detail?.check) return;
      setSettingsOpen(false);
      setAppsOpen(true);
    };
    window.addEventListener("kollab:open-apps", openApps);
    return () => window.removeEventListener("kollab:open-apps", openApps);
  }, [activeSession]);

  useEffect(() => {
    setContextCompactionStatus(null);
  }, [activeId]);

  // Startup, another folder and a change in Settings each read the providers, and those reads can overlap: an answer
  // for a folder that is no longer chosen, or older than the last one that counted, does not count. A failed read
  // counts too: what home knew may be out of date, so the folder has no answer again (#3353).
  const providerReads = useRef({ asked: 0, last: 0 });
  const readProviders = useCallback(async (folder: string) => {
    const read = ++providerReads.current.asked;
    const counts = () => {
      if (folder !== workspacePathRef.current.trim() || read < providerReads.current.last) return false;
      providerReads.current.last = read;
      return true;
    };
    const result = await api.listProfiles(folder).catch((reason) => {
      if (counts()) setStartedFor(null);
      throw reason;
    });
    if (!counts()) return;
    setProfiles((current) => reuseIfEqual(current, result.profiles || []));
    setProfilesLoaded(true);
    // New Session starts on the default loadout when there is one, else the active profile's own model. A model picked
    // by hand stays (#957, #2743).
    if (!pickedByHandRef.current) {
      const start = startingChoice(result.profiles || [], result.active, result.default_loadout);
      setSelectedProfile(start.profile);
      setSelectedPick({ provider: start.provider, model: start.model, effort: start.effort });
    }
    setStartedFor(folder);
  }, []);

  const { stamp: stampHidden, sync: syncHidden } = hiddenAgents;
  const { stamp: stampOrder, sync: syncOrder } = sidebarOrder;
  const [sessionGate] = useState(createSessionRefreshGate);
  const loadSessions = useCallback(async (signal?: AbortSignal) => {
    const hiddenStamp = stampHidden();
    const orderStamp = stampOrder();
    const isCurrent = sessionGate.startList();
    const result = await api.listSessions(signal);
    const next = result.sessions || [];
    if (!isCurrent() || signal?.aborted) return next;
    setSessions((current) => reuseIfEqual(current, next));
    const network = result.network ?? { device: "", remote: [] };
    const offline = result.offline ?? [];
    setNetwork((current) => reuseIfEqual(current, network));
    setOffline((current) => reuseIfEqual(current, offline));
    syncHidden(hiddenStamp, result.hidden);
    void syncDock(result.dock_revision);
    syncOrder(orderStamp, {
      order: result.order ?? [],
      revision: result.order_revision ?? 0,
      warning: result.order_warning ?? null,
    });
    return next;
  }, [stampHidden, syncHidden, stampOrder, syncOrder, syncDock, sessionGate]);

  const loadProfiles = useCallback(async () => {
    // Keep last known profiles if unavailable: the folder effect below asks again and shows why.
    await readProviders(workspacePathRef.current.trim()).catch(() => {});
    try {
      const result = await api.listLoadouts();
      setLoadouts((current) => reuseIfEqual(current, result.loadouts || []));
    } catch {
      // Keep last known loadouts if unavailable.
    }
  }, [readProviders]);

  const applyLaunchPool = useCallback((next: AgentPoolEntry[]) => {
    setLaunchPool((current) => (JSON.stringify(current) === JSON.stringify(next) ? current : next));
  }, []);

  // An agent taken in the folder cannot be the one New Session starts, so the pick
  // falls to the first free one (the next free agent in that folder).
  useEffect(() => {
    setSelectedIdentity((current) => keepPick(current, launchChoices));
  }, [launchChoices]);

  // A person who opens a list of agents gets a new one at once (#2161).
  const agentPoll = useRef<ReturnType<typeof startBackgroundPoll> | null>(null);
  const onAgentListOpen = useCallback(() => agentPoll.current?.now(), []);

  const refreshAgentPool = useCallback(async (includeLaunchPool = true) => {
    try {
      const [result, launch] = await Promise.all([
        api.listAgentPool(true),
        includeLaunchPool ? api.listLaunchPool(workspacePathRef.current.trim()) : null,
      ]);
      agentPoll.current?.drop();
      const next = result.agents || [];
      setAgents(next);
      setLiveAgents(result.live || []);
      setRestartAgents(result.restart_agents === true);
      if (launch) applyLaunchPool(launch.agents || []);
      return next;
    } catch {
      setAgents([]);
      setLiveAgents([]);
      if (includeLaunchPool) setLaunchPool([]);
      return [];
    }
  }, [applyLaunchPool]);

  // Another folder lists other free agents: ask again when the pick changes.
  useEffect(() => {
    let stale = false;
    api
      .listLaunchPool(workspacePath.trim())
      .then((result) => {
        if (stale) return;
        agentPoll.current?.drop();
        applyLaunchPool(result.agents || []);
      })
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [workspacePath, applyLaunchPool]);

  // A folder's own .kollab/agents add Types the others lack: ask again when the pick changes.
  useEffect(() => {
    let stale = false;
    if (settingsOpen) return;
    const workspace = workspacePath.trim();
    api.listAgentBundles(workspace).then(
      (result) => {
        if (!stale) {
          setBundles(result.bundles || []);
          setBundlesWorkspace(workspace);
        }
      },
      () => {
        if (!stale) {
          setBundles([]);
          setBundlesWorkspace(workspace);
        }
      },
    );
    return () => { stale = true; };
  }, [workspacePath, settingsOpen]);

  // The session's event stream carries what the chat's own stream does not: supervisor alerts, compaction, agent
  // restarts, and the activity of a turn this page did not start. The chat itself follows its store (ChatSession).
  useEffect(() => {
    const controller = new AbortController();
    const retryTimerRef = { current: null as number | null };
    let refreshTimer: number | null = null;
    // The trajectory view reloads on refreshSignal, and the session list follows the same events.
    // Coalesce bursts of SSE events within 200 ms so one turn does not trigger duplicate refreshes (#2055).
    const runRefreshAfterEvent = async () => {
      try {
        await loadSessions(controller.signal);
      } catch {
        // Retry on the next event or polling cycle.
        return;
      }
      if (controller.signal.aborted) return;
      refreshSignalRef.current += 1;
      setRefreshSignal(refreshSignalRef.current);
    };
    const refreshAfterEvent = () => {
      if (controller.signal.aborted || refreshTimer !== null) return;
      refreshTimer = window.setTimeout(() => {
        refreshTimer = null;
        if (!controller.signal.aborted) void runRefreshAfterEvent();
      }, 200);
    };
    const resetEventActivity = () => {
      eventActivityRef.current = NO_LIVE_ACTIVITY;
      setEventActivity(null);
    };
    const followEvents = async () => {
      resetEventActivity();
      setSupervisorEvents([]);
      while (!controller.signal.aborted && activeId) {
        try {
          await api.streamEvents(activeId, controller.signal, (event) => {
            const type = event.type ?? "";
            if (type === "agent_restart_failed" && event.session_id === activeId) {
              setAgentRestart({
                sessionId: activeId,
                waiting: false,
                failure: "The conversation could not be saved.",
                tooOld: false,
              });
            }
            if (type === "supervisor_alert") setSupervisorEvents((prev) => [...prev.slice(-19), event]);

            const compactionStatus = parseContextCompactionStatus(event);
            if (compactionStatus !== undefined) {
              setContextCompactionStatus(compactionStatus);
            }
            // Same-value sets bail out, so a token stream does not re-render App.
            eventActivityRef.current = nextLiveActivity(eventActivityRef.current, event);
            setEventActivity(liveActivity(eventActivityRef.current));
            if (refreshesSessionData(type)) refreshAfterEvent();
          }, () => {
            resetEventActivity();
            // The boot fetch covers the first open. A reconnect may have missed the last turn's end.
            if (eventStreamOpenedRef.current) refreshAfterEvent();
            eventStreamOpenedRef.current = true;
          });
        } catch {
          if (controller.signal.aborted) break;
          await waitForRetry(controller.signal, 1000, retryTimerRef);
          continue;
        }
        await waitForRetry(controller.signal, 50, retryTimerRef);
      }
    };
    void followEvents();
    return () => {
      controller.abort();
      if (refreshTimer !== null) window.clearTimeout(refreshTimer);
      if (retryTimerRef.current !== null) window.clearTimeout(retryTimerRef.current);
    };
  }, [activeId, loadSessions]);

  useEffect(() => {
    // The boot effect already loaded these lists. PhoneLink uses events
    // for active sessions and a slower fallback for the sidebar.
    const every = inPhoneApp(location.pathname) ? 15_000 : 3_000;
    const chats = startBackgroundPoll(async (signal) => {
      const watched = activeIdRef.current;
      const next = await loadSessions(signal);
      // Deleted elsewhere (another tab, the CLI, a dead daemon): close it
      // instead of retrying its streams every second. Only when the open
      // session did not change mid-request, so a new one is never closed.
      if (!signal.aborted && watched && watched === activeIdRef.current && !next.some((item) => item.session_id === watched)) {
        setActiveId(null);
      }
    }, every);
    const agents = startBackgroundPoll(async (signal, fresh) => {
      // Live hub state for the sidebar gems; skip the update when nothing
      // moved so the chat does not re-render every poll.
      const [poolResult, launchResult] = await api.pollAgents(workspacePathRef.current.trim(), signal, fresh);
      if (signal.aborted) return;
      const { agents: pool = [], live: running = [], restart_agents: restartFlag } = poolResult;
      setRestartAgents(restartFlag === true);
      setAgents((current) => (JSON.stringify(current) === JSON.stringify(pool) ? current : pool));
      setLiveAgents((current) => (JSON.stringify(current) === JSON.stringify(running) ? current : running));
      applyLaunchPool(launchResult.agents || []);
    }, every);
    agentPoll.current = agents;
    return () => {
      chats.stop();
      agents.stop();
    };
  }, [applyLaunchPool, loadSessions]);

  // A page served from an older (or newer) bundle than the running engine can
  // hit renamed API fields. Warn instead of failing; reload clears it.
  const [versionMismatch, setVersionMismatch] = useState<{ page: string; pageBuild: string; engine: string } | null>(null);
  const [updateInfo, setUpdateInfo] = useState<Awaited<ReturnType<EngineApi["checkForUpdate"]>> | null>(null);
  const [desktopUpdateProgress, setDesktopUpdateProgress] = useState<DesktopUpdateProgress | null>(null);
  const [updateBusy, setUpdateBusy] = useState(false);
  const [updateCheckBusy, setUpdateCheckBusy] = useState(false);
  const [updateCheckError, setUpdateCheckError] = useState(false);
  const [updateRetryFailed, setUpdateRetryFailed] = useState(false);
  const [updateRetryWaiting, setUpdateRetryWaiting] = useState(false);
  // A manual Check Again asked for the newest result; only then may a current or failed result show.
  const [updateCheckRequested, setUpdateCheckRequested] = useState(false);
  // Bumped whenever the notice is closed, so a manual check still in flight cannot bring it back.
  const updateGeneration = useRef(0);
  // Set when closing a release could not be recorded: the notice stays open and says so.
  const [updateDismissFailure, setUpdateDismissFailure] = useState<string | null>(null);
  // The engine's own version (GET /version): what a chat's agent is compared with.
  const [engineVersion, setEngineVersion] = useState("");
  // One restart asked for from a chat's notice, until that agent publishes the engine's version.
  const [agentRestart, setAgentRestart] = useState<{ sessionId: string; waiting: boolean; failure: string; tooOld: boolean } | null>(null);
  // Notices put away for this page load, by chat and agent process.
  const [dismissedVersionNotices, setDismissedVersionNotices] = useState<ReadonlySet<string>>(() => new Set());
  // Knocks on this device (#3037): the notice put away for this page load, by what it said.
  const [dismissedKnockNotice, setDismissedKnockNotice] = useState("");
  const knock = knockNotice(network);
  // Knocks belong to one folder's device: open the card on a chat there, not on
  // whichever chat is open (or none) (#3037, #3075).
  const openKnocksIn = (folder?: string) => {
    const there = activeSession?.workspace === folder
      ? activeSession
      : sessions.find((item) => item.workspace === folder && !item.device); // detached agents are external
    if (!there) {
      // No chat in that folder to open it on: Settings > Network > Knocks is the same list.
      openSettings({ tab: "network", intent: "knocks" });
      return;
    }
    if (there === activeSession) {
      requestKnocksOpen(there.session_id);
      return;
    }
    void selectSession(there.session_id).then((opened) => {
      if (opened) requestKnocksOpen(there.session_id);
    });
  };
  const knockCard = knock && knock.key !== dismissedKnockNotice ? (
    <KnockCard
      notice={knock}
      onOpen={() => openKnocksIn(knock.folder)}
      onDismiss={() => setDismissedKnockNotice(knock.key)}
    />
  ) : null;

  useEffect(() => {
    if (__KOLLAB_STORE_BUILD__) return;
    let active = true;
    // A failed passive check on page load stays quiet: nothing the user can act on.
    void api.checkForUpdate().then((result) => {
      if (active) setUpdateInfo(result);
    }).catch(() => undefined);
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const retryAt = updateInfo?.retry_at;
    if (!retryAt) {
      setUpdateRetryWaiting(false);
      return;
    }
    const delay = retryAt * 1000 - Date.now();
    if (delay <= 0) {
      setUpdateRetryWaiting(false);
      return;
    }
    setUpdateRetryWaiting(true);
    const timer = window.setTimeout(() => setUpdateRetryWaiting(false), delay);
    return () => window.clearTimeout(timer);
  }, [updateInfo?.retry_at]);

  useEffect(() => {
    const snoozedUntil = updateInfo?.snoozed_until;
    if (!snoozedUntil) return;
    const delay = snoozedUntil * 1000 - Date.now();
    const timer = window.setTimeout(() => {
      setUpdateInfo((previous) => previous
        ? { ...previous, snoozed_version: null, snoozed_until: null }
        : previous);
    }, Math.max(0, delay));
    return () => window.clearTimeout(timer);
  }, [updateInfo?.snoozed_until]);

  useEffect(() => {
    const onDesktopUpdateProgress = (event: Event) => {
      const detail = (event as CustomEvent<DesktopUpdateProgress>).detail;
      if (detail?.stage === "cancelled") {
        setDesktopUpdateProgress(null);
        setUpdateBusy(false);
      } else if (detail && ["checking", "downloading", "verifying", "installing", "restarting", "failed"].includes(detail.stage)) {
        setDesktopUpdateProgress(detail);
        setUpdateBusy(detail.stage !== "failed");
      }
    };
    window.addEventListener("kollab-update-progress", onDesktopUpdateProgress);
    return () => window.removeEventListener("kollab-update-progress", onDesktopUpdateProgress);
  }, []);

  const hideUpdateNotice = () => {
    updateGeneration.current += 1;
    setUpdateDismissFailure(null);
    setUpdateInfo(null);
    setUpdateCheckError(false);
    setUpdateRetryFailed(false);
    setUpdateCheckRequested(false);
    setUpdateCheckBusy(false);
    setDesktopUpdateProgress(null);
  };

  // Hides the release for a day on this computer's engine; the notice returns after that.
  const remindUpdateNoticeLater = () => {
    const version = updateInfo?.release?.version;
    if (!version) return;
    setUpdateDismissFailure(null);
    void api.remindUpdateLater(version).then(hideUpdateNotice, () => {
      setUpdateDismissFailure("Couldn’t save that. Try Remind me later again.");
    });
  };

  const retryUpdateCheck = async () => {
    const generation = updateGeneration.current;
    setUpdateCheckRequested(true);
    setUpdateCheckBusy(true);
    setUpdateRetryFailed(false);
    try {
      const result = await api.checkForUpdate(true);
      if (generation !== updateGeneration.current) return;
      setUpdateInfo(result);
      setUpdateCheckError(false);
      setUpdateRetryFailed(result.status === "failed");
    } catch {
      if (generation !== updateGeneration.current) return;
      setUpdateCheckError(true);
      setUpdateInfo((previous) => previous ? { ...previous, status: "failed", available: false } : previous);
      setUpdateRetryFailed(true);
    } finally {
      setUpdateCheckBusy(false);
    }
  };

  const updateStatus = updateInfo?.status ?? (updateCheckError ? "failed" : null);
  const updateRetryBlocked = updateCheckBusy
    || updateRetryWaiting
    || Boolean(updateInfo?.retry_at && Date.now() < updateInfo.retry_at * 1000);
  const desktopUpdateActive = desktopUpdateProgress !== null && desktopUpdateProgress.stage !== "failed";
  const updateNoticeMessage = updateCheckBusy
    ? "Checking for updates…"
    : updateStatus === "available"
      ? `Kollab ${updateInfo?.release?.version ?? "update"} is available.`
      : updateStatus === "current"
        ? `Kollab is up to date.${updateInfo?.last_successful_check ? ` Last successful check: ${new Date(updateInfo.last_successful_check * 1000).toLocaleString()}.` : ""}`
        : updateStatus === "disabled"
          ? "Update checks are off."
          : updateStatus === "failed"
            ? `${updateRetryFailed ? "Update check failed again." : "Couldn't check for updates."}${updateInfo?.retry_reason === "rate_limit" && updateInfo.retry_at ? ` GitHub is rate limiting checks. Try again after ${new Date(updateInfo.retry_at * 1000).toLocaleTimeString()}.` : updateInfo?.retry_reason === "retry" && updateInfo.retry_at ? ` Try again after ${new Date(updateInfo.retry_at * 1000).toLocaleTimeString()}.` : ""}${updateInfo?.last_successful_check ? ` Last successful check: ${new Date(updateInfo.last_successful_check * 1000).toLocaleString()}.` : ""}`
            : "";

  const applyAvailableUpdate = async () => {
    if (updateBusy || desktopUpdateProgress && desktopUpdateProgress.stage !== "failed") return;
    setDesktopUpdateProgress(null);
    setUpdateBusy(true);
    let desktopHandoff = false;
    try {
      const result = await api.applyUpdate();
      const desktop = (window as { kollabDesktop?: { update?: string } }).kollabDesktop;
      // Kollab.app updates whole: inside its window the app installs the update.
      if (result.method === "app" && desktop?.update) {
        desktopHandoff = true;
        window.location.href = desktop.update;
      }
      else if (result.success && result.changed) window.location.reload();
      else window.alert(result.message);
    } catch (error) {
      window.alert(errorText(error));
    } finally {
      if (!desktopHandoff) setUpdateBusy(false);
    }
  };

  // Chats whose stream found an agent older than the chat stream; a new store for the session starts clean.
  const [outdatedChats, setOutdatedChats] = useState<ReadonlySet<string>>(() => new Set());
  const markChatOutdated = useCallback((sessionId: string, outdated: boolean) => {
    setOutdatedChats((current) => {
      if (current.has(sessionId) === outdated) return current;
      const next = new Set(current);
      if (outdated) next.add(sessionId);
      else next.delete(sessionId);
      return next;
    });
  }, []);
  // The open chat's agent against the engine: older code gets a line above the chat (#968).
  const activeAgent = activeSession ? liveAgentOf(activeSession, liveAgents) : undefined;
  const chatOutdated = Boolean(activeSession && outdatedChats.has(activeSession.session_id));
  const versionNotice = agentVersionNotice({
    engineVersion,
    agent: activeAgent,
    restartAgents,
    chatOutdated,
    chatName: activeSession?.identity || activeSession?.agent || "",
  });
  const agentIsCurrent = Boolean(activeAgent && engineVersion && activeAgent.version === engineVersion);
  const versionNoticeKeyHere = versionNoticeKey(activeSession?.session_id, activeAgent?.agent_id, chatOutdated);
  const restartHere = agentRestart && agentRestart.sessionId === activeId ? agentRestart : null;
  const restartActiveAgent = async (sessionId = activeSession?.session_id) => {
    if (!sessionId) return;
    setAgentRestart({ sessionId, waiting: false, failure: "", tooOld: false });
    try {
      const result = await api.restartAgent(sessionId);
      setAgentRestart({ sessionId, waiting: result.waiting_for_turn, failure: "", tooOld: false });
    } catch (error) {
      setAgentRestart({ sessionId, waiting: false, failure: errorText(error), tooOld: isAgentTooOld(error) });
    }
  };
  const daemonNotice: DaemonNoticeProps = {
    notice: versionNotice,
    busy: Boolean(restartHere) && !restartHere?.failure,
    waiting: restartHere?.waiting ?? false,
    failure: restartHere?.failure ?? "",
    tooOld: restartHere?.tooOld ?? false,
    onRestart: () => void restartActiveAgent(),
  };
  // Once the agent runs the engine's version (or is gone from presence) the ask is over.
  useEffect(() => {
    if (!agentRestart) return;
    const session = sessions.find((item) => item.session_id === agentRestart.sessionId);
    if (agentRestart.sessionId === activeId ? !versionNotice :
      !session || (engineVersion && liveAgentOf(session, liveAgents)?.version === engineVersion)) setAgentRestart(null);
  }, [versionNotice, agentRestart, activeId, liveAgents, sessions, engineVersion]);
  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const config = await api.loadConfig();
        if (!mounted) return;
        const bundle = __APP_VERSION__;
        const engine = (config?.engine_version || "").trim();
        setEngineVersion(engine);
        const identity = compareBuildIdentity(engine, bundle, __KOLLAB_BUILD_SHA__);
        if (identity !== "mismatch") return;
        const buildSha = __KOLLAB_BUILD_SHA__;
        const pageBuild = /^[0-9a-f]{8,}$/i.test(buildSha) ? buildSha.slice(0, 8) : "unknown";
        setVersionMismatch({ page: bundle, pageBuild, engine: engine.slice(0, 80) });
      } catch {
        // The session bootstrap effect surfaces WebUI host/origin denials.
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    // Startup runs once: a run that finds a chat open or being opened leaves it alone.
    if (openedRef.current) return;
    let mounted = true;
    const operation = ++operationRef.current;
    (async () => {
      setBusy(true);
      setBusyMessage("Connecting to kollab…");
      await api.loadConfig();
      const [result, , loadoutResult, agentResult] = await Promise.all([
        loadSessions(),
        readProviders(workspacePathRef.current.trim()).catch(() => {}), // the effect below asks again and shows why
        api.listLoadouts().catch(() => ({ loadouts: [], count: 0 })),
        refreshAgentPool(false),
      ]);
      if (!mounted || operation !== operationRef.current) return;
      setProfilesLoaded(true);
      setLoadouts(loadoutResult.loadouts || []);
      const nextAgents = agentResult || [];
      setAgents(nextAgents);
      // Restore this engine's newest chat unless the person has opened one.
      const first = chatToRestore(result, openedRef.current, inPhoneApp(window.location.pathname));
      if (first) {
        setBusyMessage("Restoring session…");
        openedRef.current = true;
        setActiveId(first.session_id);
      } else if (noGuideYet()) {
        // First run: nothing to restore and no dismissal on record.
        setSetupGuideOpen(true);
      }
      // What's New never competes with a first run's setup guide or opens over the store demo.
      if (!firstRun && !inStoreDemo(window.location.search)) {
        void (async () => {
          const decision = decideWhatsNew({
            result: await loadCanonicalWhatsNew(),
            seenRaw: readWhatsNewSeenRaw(),
            firstRun,
          });
          if (!mounted || operation !== operationRef.current) return;
          if (decision.show && decision.release) {
            setWhatsNewRelease(decision.release);
            setWhatsNewDialogOpen(true);
          }
        })();
      }
      setError(null);
    })()
      .catch((reason) => {
        if (mounted && operation === operationRef.current) {
          setError(errorText(reason));
        }
      })
      .finally(() => {
        if (mounted && operation === operationRef.current) setBusy(false);
      });
    return () => {
      mounted = false;
    };
  }, [firstRun, loadSessions, readProviders, refreshAgentPool]);

  // The providers and the default loadout belong to the folder a session starts in: that folder's own project and
  // local config can set them. An idle page without an answer for that folder asks: the Workspace field changed, or
  // the last read failed (#957, #3353).
  useEffect(() => {
    const folder = workspacePath.trim();
    if (folder === startedFor) return;
    if (startedFor !== null) { // that folder was left: its answer is out, also on the way back
      setStartedFor(null);
      return;
    }
    if (busy) return;
    let stale = false;
    providerReads.current.last = providerReads.current.asked + 1; // an answer to an earlier visit does not count
    readProviders(folder).catch((reason) => {
      if (!stale) setFolderError(errorText(reason));
    });
    return () => {
      stale = true;
      setFolderError(null);
    };
  }, [workspacePath, startedFor, busy, readProviders]);

  /** What a session starting in `folder` runs on: the form's pick, else that folder's default loadout (#957). */
  const startChoiceFor = (
    folder: string,
    forOfflineAgent = false,
    signal?: AbortSignal,
  ): Promise<ModelChoice> =>
    resolveStartChoice({
      shown: { profile: selectedProfile, ...selectedPick },
      folder,
      startedFor,
      pickedByHand: pickedByHandRef.current,
      forOfflineAgent,
      folderDefault: async () => {
        const result = signal ? await api.listProfiles(folder, "", signal) : await api.listProfiles(folder);
        const start = startingChoice(result.profiles || [], result.active, result.default_loadout);
        return { profile: start.profile, provider: start.provider, model: start.model, effort: start.effort };
      },
    });

  /** New Session's picks, or an offline agent's own (`pick`). Resolves true once its chat is open. */
  const createSession = async (
    pick: {
      identity?: string;
      agent?: string;
      workspace?: string;
      restore?: boolean;
      resumeConversationId?: string;
    } = {},
    offlineStart?: { target: OfflineWakeTarget; key: string; reconcileOnly: boolean },
  ): Promise<boolean> => {
    openedRef.current = true;
    const operation = ++operationRef.current;
    if (!offlineStart) {
      setBusy(true);
      setBusyMessage("Starting kollab (first start can take ~10 seconds)…");
    }
    setError(null);
    setPickFailure(null);
    setCreationError(null);
    let mayHaveCreated = false;
    try {
      const folder = pick.workspace || workspacePath.trim();
      const keptByHand = !pick.restore && pickedByHandRef.current; // only a pick made in the form is the agent's own
      let selectedStart: ModelChoice | undefined;
      let created: { session: Session; pickError?: string } | undefined;
      const createForChoice = (
        start: ModelChoice,
        signal?: AbortSignal,
        resumeConversationId = pick.resumeConversationId,
      ) => createWithPick(
        (body) => signal ? api.createSession(body, signal) : api.createSession(body),
        {
          restore_pick: pick.restore || undefined,
          profile: start.profile || "default",
          // Pin what New Session shows. "default" is only a placeholder until
          // such a bundle exists (the first daemon start seeds it).
          agent: pick.identity
            ? pick.agent
            : bundles.some((bundle) => bundle.name === selectedBundle)
              ? selectedBundle
              : undefined,
          identity: pick.identity || selectedIdentity || undefined,
          resume_conversation_id: resumeConversationId,
          workspace: folder || undefined,
          // The chosen model and effort ride on the start itself, so no turn reaches the agent on the profile's own
          // first (#2312). Only one picked by hand in the form is kept as the agent's pick.
          ...createRequestPick(start, keptByHand),
        },
      );

      if (offlineStart) {
        const outcome = await startOfflineWake({
          target: offlineStart.target,
          allowCreate: !offlineStart.reconcileOnly,
          preflight: (signal) => startChoiceFor(folder, true, signal),
          create: async (choice, signal, target) => {
            selectedStart = choice;
            mayHaveCreated = true;
            created = await createForChoice(choice, signal, target.conversationId);
            return created.session;
          },
          listSessions: async (signal) => (await api.listSessions(signal)).sessions || [],
          onPhase: (phase) => updateOfflineWakeState(offlineStart.key, { phase }),
        });
        if (outcome.status === "failed") {
          updateOfflineWakeState(offlineStart.key, { phase: "error", error: errorText(outcome.error) });
          return false;
        }
        if (outcome.status === "uncertain") {
          updateOfflineWakeState(offlineStart.key, {
            phase: "uncertain",
            error: "Couldn't confirm whether this agent started. Click to check again; no new session will be created while status is unclear.",
          });
          return false;
        }
        mayHaveCreated = true;
        created ??= { session: outcome.session };
      } else {
        // An offline agent comes back on what it last ran on (#2312): the engine restores that. One that never
        // ran starts on this folder's default (#957), as New Session does, and the engine says which it was.
        const start: ModelChoice = await startChoiceFor(folder, Boolean(pick.restore));
        selectedStart = start;
        created = await createForChoice(start);
      }

      if (!created) throw new Error("The session start finished without a session to open.");
      const start = selectedStart;

      const session = created.session;
      if (session.pick_save_warning) setError(session.pick_save_warning);
      if (created.pickError && start) {
        // The agent started on the profile's own: say why, and Try Again applies the chosen pick (#2312).
        setPickFailure({
          sessionId: session.session_id,
          pick: start,
          reason: created.pickError,
          ran: runningKey(session),
          retrying: false,
          remember: keptByHand,
        });
      }
      if (start && !created.pickError && needsFallbackApply(start, session)) {
        // A session starts on a profile; the picked model and effort go on next. A restored one already runs its own.
        const pick = { ...start };
        // Only a model picked by hand in the form is the agent's own choice; a folder default is not kept (#2312).
        try {
          const applied = offlineStart
            ? await withOfflineWakeDeadline(
                "offline agent model selection",
                OFFLINE_WAKE_TIMEOUTS.applyMs,
                (signal) => applyModelChoice(api, session, pick, keptByHand, signal),
              )
            : await applyModelChoice(api, session, pick, keptByHand);
          if (applied.pick_save_warning) setError(applied.pick_save_warning);
        } catch (reason) {
          setPickFailure({
            sessionId: session.session_id,
            pick,
            reason: errorText(reason),
            ran: runningKey(stateAfterPick(reason, session)),
            retrying: false,
            remember: keptByHand,
          });
        }
      }
      const notTaken = pickNotTaken(session, keptByHand);
      if (notTaken) {
        // Say so rather than leave the agent on a default it was not picked for (#2312); Try Again re-applies the pick.
        setPickFailure({
          sessionId: session.session_id,
          ...notTaken,
          ran: runningKey(session),
          retrying: false,
        });
      }

      if (offlineStart) {
        publishOfflineSession(session, offlineStart.target, {
          invalidate: () => sessionGate.recordCreate(),
          upsert: (createdSession) => setSessions((current) => {
            const existing = current.findIndex((item) => item.session_id === createdSession.session_id);
            if (existing < 0) return [createdSession, ...current];
            return current.map((item, index) => index === existing ? createdSession : item);
          }),
          removeOffline: (target) => {
            setOffline((current) => current.filter((item) =>
              item.identity !== target.identity || item.workspace !== target.workspace,
            ));
            updateOfflineWakeState(offlineStart.key);
          },
          activate: (sessionId) => {
            if (operation === operationRef.current) setActiveId(sessionId);
          },
          refreshSessions: () => loadSessions(),
          refreshAgentPool: () => refreshAgentPool(),
        });
        return operation === operationRef.current;
      }

      // The session list must hold the new chat before it becomes the active one.
      await loadSessions();
      await refreshAgentPool();
      if (operation !== operationRef.current) return false;
      setActiveId(session.session_id);
      return true;
    } catch (reason) {
      if (offlineStart) {
        updateOfflineWakeState(offlineStart.key, mayHaveCreated
          ? {
              phase: "uncertain",
              error: "The session may have started, but the app could not finish opening it. Click to check again; no new session will be created while status is unclear.",
            }
          : { phase: "error", error: errorText(reason) });
      } else if (operation === operationRef.current) {
        setError(errorText(reason));
        setCreationError(errorText(reason));
      }
    } finally {
      if (!offlineStart && operation === operationRef.current) {
        setBusy(false);
        setBusyMessage("");
      }
    }
    return false;
  };

  /** Start an agent that ran here before, as itself: its vault brings back what it knew. */
  const startOffline = (identity: string, workspace: string, conversationId?: string) => {
    const target: OfflineWakeTarget = { identity, workspace, conversationId };
    const key = offlineWakeKey(target);
    if (!claimOfflineWake(offlineWakeInFlightRef.current, key)) return Promise.resolve(false);
    const reconcileOnly = offlineWakeStatesRef.current[key]?.phase === "uncertain";
    updateOfflineWakeState(key, { phase: reconcileOnly ? "checking" : "starting" });
    const bundle =
      identity === "koordinator" ? identity : agents.find((agent) => agent.name === identity)?.agent_type;
    return createSession({
      identity,
      agent: bundle && bundles.some((item) => item.name === bundle) ? bundle : undefined,
      workspace,
      restore: true,
      resumeConversationId: conversationId,
    }, { target, key, reconcileOnly }).finally(() => {
      releaseOfflineWake(offlineWakeInFlightRef.current, key);
    });
  };

  /** Open an agent on another computer. With no agent here on its network, start the
   * koordinator of that network's folder to carry it first (GET /sessions `network`). */
  const selectRemote = async (handle: string): Promise<boolean> => {
    openedRef.current = true;
    const operation = ++operationRef.current;
    setOpening({ id: handle });
    try {
      if (await prepareRemoteOpen(api, network, handle, selectedProfile || "default") === "open") {
        if (operation !== operationRef.current) return false;
        return selectSession(handle);
      }
      if (operation !== operationRef.current) return false;
      const deadline = Date.now() + 45_000;
      let liveSince = 0;
      while (Date.now() < deadline) {
        const result = await api.listSessions();
        if (operation !== operationRef.current) return false;
        const now = networkOf(result.network ?? { device: "", remote: [] }, handle);
        const remote = now.live ? now.agents : [];
        if (remote.some((agent) => agent.handle === handle && agent.state !== "offline")) {
          await loadSessions();
          if (operation !== operationRef.current) return false;
          return selectSession(handle);
        }
        // A carrier that just joined answers before its relay directory arrives (read every
        // 15 s, plugins/hub/relay_agent.py:remote_agents), and until then every saved agent
        // reads offline: only give up once it has had time to list (seen live: ~18 s).
        // ponytail: fixed grace; a "directory read" flag in network_status could end it early.
        if (now.live && !liveSince) liveSince = Date.now();
        if (liveSince && Date.now() - liveSince > 25_000 && remote.some((agent) => agent.handle === handle)) break;
        await new Promise((resolve) => setTimeout(resolve, 1500));
        if (operation !== operationRef.current) return false;
      }
      await loadSessions();
      if (operation !== operationRef.current) return false;
      setOpening({ id: handle, error: `${handle} is not on the network right now.` });
    } catch (reason) {
      if (operation === operationRef.current) {
        setOpening({ id: handle, error: errorText(reason) });
      }
    }
    return false;
  };

  const deleteSession = async (sessionId: string) => {
    openedRef.current = true;
    const operation = ++operationRef.current;
    setError(null);
    setBusy(true);
    setBusyMessage("Stopping session…");
    try {
      await api.deleteSession(sessionId);
      forgetComposerText(sessionId);
      const result = await loadSessions();
      await refreshAgentPool();
      if (operation !== operationRef.current) return;
      const next = [...result].reverse().find((session) => !session.external);
      if (!next) {
        setActiveId(null);
      } else if (
        sessionId === activeId ||
        !result.some((item) => item.session_id === activeId)
      ) {
        // If the active session was removed, select the most recent remaining
        // session. Deleting any other session must not unexpectedly navigate
        // away from the conversation the user is currently viewing.
        setActiveId(next.session_id);
      }
      // Otherwise the open chat stays as it is; the session list is already refreshed.
    } catch (reason) {
      if (operation === operationRef.current) {
        setError(`This session was not deleted. ${errorText(reason)}`);
      }
    } finally {
      if (operation === operationRef.current) {
        setBusy(false);
        setBusyMessage("");
      }
    }
  };

  /** Resolves true once the chat is open (false if it failed or a newer click took over). */
  const selectSession = async (sessionId: string): Promise<boolean> => {
    openedRef.current = true;
    const operation = ++operationRef.current;
    setBusy(true);
    setBusyMessage("Loading conversation…");
    setOpening({ id: sessionId });
    try {
      // An agent on another computer (agent@device) is listed once the engine
      // opens it, which asking for it does.
      const nextSessions = sessions.some((item) => item.session_id === sessionId)
        ? sessions
        : [...sessions, await api.getSession(sessionId)];
      if (operation !== operationRef.current) return false;
      setSessions(nextSessions);
      // The error notice describes the chat that was open when it happened; opening another clears it.
      setActiveId(sessionId);
      setError(null);
      setOpening(null);
      return true;
    } catch (reason) {
      if (operation === operationRef.current) {
        setOpening({ id: sessionId, error: errorText(reason) });
      }
    } finally {
      if (operation === operationRef.current) {
        setBusy(false);
        setBusyMessage("");
      }
    }
    return false;
  };

  // The engine emptied the conversation. The open chat's stream brings the new rows, so only what lives outside the
  // chat is refreshed here: the session list and the trajectory.
  const refreshAfterClear = async () => {
    await loadSessions();
    refreshSignalRef.current += 1;
    setRefreshSignal(refreshSignalRef.current);
  };

  const openSettings = useCallback((request?: PanelOpenRequest) => {
    if (request && "screen" in request) {
      // A slash command whose screen is not a Settings tab (#2671).
      if (request.screen === "agents") {
        setAgentLibraryInitialTab("rosters");
        setAgentsOpen(true);
      } else if (request.screen === "apps") {
        setAppsOpen(true);
      } else {
        navigateToWhatsNew();
      }
      return;
    }
    if (request?.tab === "session") {
      setAgentSettingsFor(activeId || null);
      setAgentSettingsTarget(activeSession ?? null);
      setAgentSettingsTab("session");
      setSettingsMode("agent");
    } else {
      setAgentSettingsFor(null);
      setAgentSettingsTarget(null);
      setAppSettingsTarget(activeSession?.device ? activeSession : null);
      setSettingsMode("app");
      setSettingsTab(request?.tab ?? "configuration");
    }
    setSettingsIntent(
      request?.intent
        ? { action: request.intent, nonce: ++intentNonceRef.current }
        : null,
    );
    setSettingsJump(request?.tab ? ++intentNonceRef.current : 0);
    setSettingsOpen(true);
  }, [activeId, activeSession]);

  // The computer has one voice setup. Every screen shows how far it is, and it goes on whatever is open (#2976).
  const voiceScreen = useRef({ open: () => {}, close: () => {} });
  voiceScreen.current = { open: () => openSettings({ tab: "voice" }), close: () => setSettingsOpen(false) };
  const [voiceSetup] = useState(() => new VoiceSetup(api, {
    open: () => voiceScreen.current.open(),
    close: () => voiceScreen.current.close(),
  }));
  useEffect(() => voiceSetup.watch(), [voiceSetup]);
  useEffect(() => voiceSetup.settings(settingsOpen), [voiceSetup, settingsOpen]);

  const openProperties = (sessionId: string, _tab?: "chat", target?: Session) => {
    const session = target ?? sessions.find((item) => item.session_id === sessionId);
    if (!session?.identity) return;
    setAgentSettingsFor(sessionId);
    setAgentSettingsTarget(session);
    setAgentSettingsTab("session");
    setSettingsMode("agent");
    setSettingsOpen(true);
  };

  const switchSettingsMode = (mode: "app" | "agent") => {
    setSettingsMode(mode);
    if (mode === "agent") {
      const target = appSettingsTarget ?? activeSession;
      setAgentSettingsFor(target?.session_id ?? null);
      setAgentSettingsTarget(target ?? null);
      setAgentSettingsTab("session");
    } else {
      const target = agentSettingsTarget ?? activeSession;
      setAppSettingsTarget(target?.device ? target : null);
      setAgentSettingsFor(null);
      setAgentSettingsTarget(null);
    }
  };
  const localSettingsSession = activeSession?.device
    ? sessions.find((session) => !session.device && !session.external)
    : host.session;
  const selectedSettingsSession = agentSettingsFor
    ? sessions.find((item) => item.session_id === agentSettingsFor) || agentSettingsTarget
    : activeSession;
  // Remote sessions can omit local fields; fill those from the active session while keeping the selected id and identity.
  const settingsSession = selectedSettingsSession && activeSession
    ? { ...activeSession, ...selectedSettingsSession, session_id: agentSettingsFor ?? selectedSettingsSession.session_id }
    : selectedSettingsSession || undefined;
  const settingsAgent = settingsSession ? liveAgentOf(settingsSession, liveAgents) : undefined;
  const settingsAreas = settingsSession
    ? agentSettingsAreas(settingsSession, settingsAgent)
    : { appearance: false, hub: false };
  const openGemStudio = () => {
    setSettingsOpen(false);
    setStudioOpen(true);
  };
  const settingsHub = settingsSession?.identity && settingsAreas.hub ? {
    on: settingsAgent ? !settingsAgent.solo : null,
    set: async (enabled: boolean) => {
      const result = await api.setSessionHub(settingsSession.session_id, enabled);
      if (result.hub !== enabled) throw new Error("This engine version does not support changing hub membership. The setting was not changed.");
      await refreshAgentPool();
    },
  } : undefined;
  // The open chat's agent speaks the samples, also when the pool does not list it.
  const speakerName = activeSession?.identity ?? (nextGem ?? agents[0])?.name;
  const speaker = agents.find((agent) => agent.name === speakerName);
  const voiceFace = speakerName ? (
    <MascotAvatar spot="voice-setup" gem={speakerName} avatar={speaker?.avatar} displayName={speaker?.display_name} caste={speaker?.caste} color={speaker?.color}
      where={activeSession?.device || activeSession?.workspace} folder={activeSession?.workspace ?? workspacePath.trim()} live animationPriority="active"
      season="auto" label={agentName(speakerName, speaker?.display_name)} />
  ) : undefined;
  const settingsAppearance = settingsSession?.identity && settingsAreas.appearance ? {
    agents,
    focus: {
      gem: settingsSession.identity,
      where: settingsSession.device || settingsSession.workspace,
      folder: settingsSession.device ? undefined : settingsSession.workspace,
    },
    // The footer has no Gem Studio icon: its all-gems list and season picker open from here.
    onOpenStudio: openGemStudio,
  } : undefined;

  // An agent on another computer: its daemon resolves a profile pick, so its Session settings list its profiles (#2304).
  const remoteSettingsId = settingsOpen && settingsMode === "agent" && settingsSession?.device ? settingsSession.session_id : "";
  const [remoteProfiles, setRemoteProfiles] = useState<{ session: string; profiles: Profile[] }>({ session: "", profiles: [] });
  useEffect(() => {
    if (!remoteSettingsId) return;
    let live = true;
    api.listProfiles("", remoteSettingsId).then(
      (result) => live && setRemoteProfiles({ session: remoteSettingsId, profiles: result.profiles }),
      () => live && setRemoteProfiles({ session: remoteSettingsId, profiles: [] }),
    );
    return () => { live = false; };
  }, [remoteSettingsId]);
  const settingsProfiles = settingsMode === "agent" && settingsSession?.device
    ? remoteProfiles.session === settingsSession.session_id ? remoteProfiles.profiles : []
    : profiles;

  const handleSessionUpdated = useCallback((updated: Session) => {
    sessionGate.recordApply();
    // A pick that applied but could not be saved would be lost on restart (#2312): say so in the existing error banner.
    if (updated.pick_save_warning) setError(updated.pick_save_warning);
    // The notice for a failed New Session pick describes what the chat ran then. Once it runs anything else (a
    // change made by hand, even one that only partly applied) the notice is no longer news; a change that did not
    // move it leaves the notice and its Try Again as they were.
    setPickFailure((current) =>
      current?.sessionId === updated.session_id && runningKey(updated) !== current.ran ? null : current,
    );
    setSessions((current) =>
      current.map((item) =>
        item.session_id === updated.session_id ? updated : item,
      ),
    );
  }, [sessionGate]);

  /** The failed New Session pick, tried again on the chat it was raised for. */
  const retryPick = async () => {
    const failed = pickFailure;
    const session = sessions.find((item) => item.session_id === failed?.sessionId);
    if (!failed || !session || failed.retrying) return;
    const trying = { ...failed, retrying: true };
    setPickFailure(trying);
    try {
      handleSessionUpdated(await applyModelChoice(api, session, failed.pick, failed.remember));
      setPickFailure((current) => (current === trying ? null : current)); // applied: the notice goes
    } catch (reason) {
      // Only the notice this retry started takes its failure: one dismissed meanwhile stays gone, and a newer
      // notice, raised for another chat, is left alone.
      setPickFailure((current) =>
        current === trying
          ? { ...failed, reason: errorText(reason), ran: runningKey(stateAfterPick(reason, session)), retrying: false }
          : current,
      );
      void loadSessions(); // what runs may have changed
    }
  };

  const aliveKey = agents.filter((agent) => agent.active).map((agent) => agent.name).join(",");
  const pluginHostActions = useRef({ returnToChat, selectSession });
  pluginHostActions.current = { returnToChat, selectSession };

  // Web plugins (docs/specs/plugins.md): loaded once per page; they reach the chat's views and chats through the host.
  useEffect(() => startPluginRuntime(api), []);
  useEffect(
    () =>
      setPluginHost({
        // A plugin tab shows in the chat, so a plugin page that opens one gives way to the chat.
        openView: (key) => {
          pluginHostActions.current.returnToChat();
          setSessionView(key);
        },
        openSession: (sessionId) => {
          pluginHostActions.current.returnToChat();
          void pluginHostActions.current.selectSession(sessionId);
        },
      }),
    [],
  );

  // The Android back button: a page goes back to where it was opened from, a view to its chat (#3401).
  useEffect(
    () =>
      answerBackButton(() => {
        const view = activeSession && !rooms.active
          ? shownView(sessionView, Boolean(activeSession.workspace), pluginRegistry.getSnapshot())
          : "chat";
        if (pageOpen) window.history.back();
        else if (view !== "chat") setSessionView("chat");
        else return false;
        return true;
      }),
    [activeSession, pageOpen, rooms.active, sessionView],
  );

  return (
    <PhoneAppSecurityBoundary>
    <GemAppearanceProvider api={api} refreshKey={aliveKey}>
      <VoiceSetupContext.Provider value={voiceSetup}>
      <AvatarImageProvider api={api}>
      <MediaImageProvider api={api}>
      <MediaViewerProvider>
      <SidebarProvider className={`safe-top safe-sides bg-muted/40 dark:bg-black ${contained ? "h-full min-h-0" : "h-[var(--visual-viewport-height,100svh)] min-h-0 translate-y-[var(--visual-viewport-offset-top,0px)]"}`}>
        <AppSidebar
          editingTypes={settingsOpen}
          rooms={rooms.rooms}
          roomId={rooms.active?.id}
          roomActivity={rooms.activity}
          onRoom={(room) => { returnToChat(); rooms.select(room); }}
          onUpdateRoom={rooms.update}
          onForgetRoom={rooms.forget}
          learnActive={learnRoute !== null}
          whatsNewActive={whatsNewActive}
          sessions={sessions}
          profiles={profiles}
          profilesLoaded={profilesLoaded}
          api={api}
          agents={agents}
          liveAgents={liveAgents}
          launchChoices={launchChoices}
          network={network}
          offline={offline}
          offlineWakeStates={offlineWakeStates}
          hiddenAgents={hiddenAgents}
          sidebarOrder={sidebarOrder}
          sharedDock={sharedDock}
          bundles={bundlesWorkspace === workspacePath.trim() ? bundles : bundles.map((bundle) => ({ ...bundle, display_name: undefined, type: undefined }))}
          selectedProfile={selectedProfile}
          selectedIdentity={selectedIdentity}
          workspacePath={workspacePath}
          onWorkspaceChange={setWorkspacePath}
          selectedBundle={selectedBundle}
          activeId={activeId}
          activeActivity={activeActivity}
          opening={opening}
          busy={busy}
          creationError={creationError}
          selectedModel={selectedPick.model}
          selectedEffort={selectedPick.effort}
          onModelPick={(choice) => {
            pickedByHandRef.current = true;
            setSelectedProfile(choice.profile);
            setSelectedPick(choice);
          }}
          onAgentListOpen={onAgentListOpen}
          onIdentityChange={(ref) => {
            // A new pick brings its own Type along.
            setSelectedIdentity(ref);
            setPickedBundle(null);
          }}
          onBundleChange={setPickedBundle}
          onApps={() => setAppsOpen(true)}
          onAgents={() => {
            setAgentLibraryInitialTab("rosters");
            setAgentsOpen(true);
          }}
          onLaunchTeam={() => {
            setAgentLibraryInitialTab("teams");
            setAgentsOpen(true);
          }}
          sidebarSettingsHost={sidebarSettingsHost}
          onSettings={(tab) => openSettings(tab ? { tab } : undefined)}
          onHalt={() => openSettings({ tab: "network", intent: "halt" })}
          onOpenKnocks={openKnocksIn}
          onLearn={() => navigateToLearn()}
          onWhatsNew={navigateToWhatsNew}
          onManageProfiles={() => openSettings({ tab: "providers" })}
          onSelectSession={(sessionId) => {
            returnToChat();
            return selectSession(sessionId);
          }}
          onSelectRemote={(...args) => {
            returnToChat();
            return selectRemote(...args);
          }}
          onStartOffline={(...args) => {
            returnToChat();
            return startOffline(...args);
          }}
          onCreate={() => {
            returnToChat();
            return createSession();
          }}
          onDelete={(id) => void deleteSession(id)}
          onProperties={openProperties}
        />
        <Suspense fallback={null}>
          <GemStudio open={studioOpen} onOpenChange={setStudioOpen} agents={agents} />
        </Suspense>
        <AgentLibrary
          api={api}
          open={agentsOpen}
          onOpenChange={setAgentsOpen}
          workspace={workspacePath.trim()}
          profile={selectedProfile}
          loadouts={loadouts}
          initialTab={agentLibraryInitialTab}
          onLaunchOpen={() => void loadProfiles()}
          onLaunched={() => {
            void loadSessions();
            void refreshAgentPool();
          }}
        />
        <SetupGuide
          api={api}
          open={setupGuideOpen}
          onOpenChange={handleSetupGuideOpenChange}
          onDismiss={() => setWelcomeGuideNotice(true)}
          onOpenSettings={(tab) => openSettings({ tab })}
          onStartSession={() => void createSession()}
        />
        <WhatsNewDialog
          open={whatsNewDialogOpen}
          release={whatsNewRelease}
          onOpenChange={setWhatsNewDialogOpen}
          onSeeAllChanges={navigateToWhatsNew}
        />
        <PluginModalHost />
        {activeSession ? (
          <AppsDialog
            api={api}
            sessionId={activeSession.session_id}
            open={appsOpen}
            onOpenChange={setAppsOpen}
            onManagePlugins={() => {
              setAppsOpen(false);
              openSettings({ tab: "plugins" });
            }}
            onChanged={() => {
              void loadSessions();
              void loadProfiles();
            }}
          />
        ) : null}
        {host.mount ? (
          <PanelHost
            key={host.key}
            api={api}
            // A live session, a halt waiter, or sessionless setup (#1114/#1115).
            session={(settingsMode === "agent" ? settingsSession ?? host.session : appSettingsTarget ?? localSettingsSession)
              ?? { session_id: "", workspace: "" }}
            displayName={agents.find((agent) => agent.name === (settingsMode === "agent" ? settingsSession?.identity : activeSession?.identity))?.display_name}
            profiles={settingsProfiles}
            onProfilesChanged={() => void loadProfiles()}
            open={settingsOpen}
            onOpenChange={(next) => { setSettingsOpen(next); if (!next) { setAgentSettingsFor(null); setAgentSettingsTarget(null); setAppSettingsTarget(null); } }}
            tab={settingsTab}
            onTabChange={setSettingsTab}
            sidebarSettingsRef={setSidebarSettingsHost}
            intent={settingsIntent}
            settingsJump={settingsJump}
            onChanged={() => {
              void loadSessions();
              void loadProfiles();
            }}
            onSessionUpdated={handleSessionUpdated}
            mode={settingsMode}
            onModeChange={switchSettingsMode}
            agentTab={agentSettingsTab}
            onAgentTabChange={setAgentSettingsTab}
            onOpenDeviceAgent={(target) => {
              setAgentSettingsFor(target.session_id);
              setAgentSettingsTarget(target);
              setAgentSettingsTab("system-prompt");
              setSettingsMode("agent");
            }}
            onOpenDeviceApp={(target) => {
              setAppSettingsTarget(target);
              setSettingsTab("configuration");
              setSettingsMode("app");
            }}
            appearance={settingsAppearance}
            onOpenStudio={settingsMode === "agent" && settingsSession?.identity && !settingsAreas.appearance ? openGemStudio : undefined}
            hub={settingsHub}
            face={voiceFace}
          />
        ) : null}
        {learnRoute ? <Suspense fallback={null}><LearnDialog route={learnRoute} onNavigate={navigateToLearn} onExit={returnToChat} /></Suspense> : null}
        <SidebarInset
          id="app-main-pane"
          tabIndex={-1}
          className={`${contained ? "h-[calc(100%-1rem)] max-h-[calc(100%-1rem)]" : "h-[calc(var(--visual-viewport-height,100svh)-1rem-var(--safe-top))] max-h-[calc(var(--visual-viewport-height,100svh)-1rem-var(--safe-top))]"} min-h-0 overflow-hidden focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring`}
        >
          {whatsNewActive ? <WhatsNewPage onExit={returnToChat} /> : null}
          {pluginPage ? <PluginPage pluginId={pluginPage.plugin} pageId={pluginPage.page} onExit={returnToChat} /> : null}
          <div className={whatsNewActive || pluginPage ? "hidden" : "contents"}>
          {/* An open chat and a room have the ring in their own header. */}
          {!rooms.active && (!activeSession || activeSession.halted) ? <VoiceSetupRing className="absolute top-2 right-3 z-20" /> : null}
          {welcomeGuideNotice ? (
            <NoticeBar onDismiss={() => setWelcomeGuideNotice(false)}>
              {WELCOME_GUIDE_DISMISSED_NOTICE}
            </NoticeBar>
          ) : null}
          {knockCard && (!activeSession || activeSession.halted) ? <div className="px-3 pt-2">{knockCard}</div> : null}
          {versionMismatch ? (
            <NoticeBar
              detail={`Page v${versionMismatch.page} · build ${versionMismatch.pageBuild} · engine v${versionMismatch.engine}`}
              actions={<NoticeAction onClick={() => window.location.reload()}>Reload</NoticeAction>}
              onDismiss={() => setVersionMismatch(null)}
            >
              This page does not match the running build. Reload to use the current Web UI.
            </NoticeBar>
          ) : null}
          {!rooms.active && versionNotice && !dismissedVersionNotices.has(versionNoticeKeyHere) ? (
            <AgentVersionNotice
              notice={versionNotice}
              busy={Boolean(restartHere) && !restartHere?.failure}
              waiting={restartHere?.waiting ?? false}
              failure={restartHere?.failure ?? ""}
              tooOld={restartHere?.tooOld ?? false}
              onRestart={() => void restartActiveAgent()}
              onDismiss={() => setDismissedVersionNotices((current) => new Set(current).add(versionNoticeKeyHere))}
            />
          ) : null}
          {pickFailure && pickFailure.sessionId === activeId ? (
            <NoticeBar
              urgent
              actions={
                <NoticeAction disabled={pickFailure.retrying} onClick={() => void retryPick()}>
                  {pickFailure.retrying ? "Trying…" : "Try Again"}
                </NoticeAction>
              }
              onDismiss={() => setPickFailure(null)}
            >
              {`Couldn't switch to ${pickLabel(pickFailure.pick)}. ${pickFailure.reason}`}
            </NoticeBar>
          ) : null}
          {!__KOLLAB_STORE_BUILD__ && (shouldShowUpdateNotice({
            status: updateStatus,
            releaseVersion: updateInfo?.release?.version ?? null,
            dismissedVersion: updateInfo?.dismissed_version ?? null,
            snoozedVersion: updateInfo?.snoozed_version ?? null,
            snoozedUntil: updateInfo?.snoozed_until ?? null,
            checkRequested: updateCheckRequested,
            checking: updateCheckBusy,
          }) || desktopUpdateProgress) ? (
            <NoticeBar
              urgent={desktopUpdateProgress?.stage === "failed"}
              detail={
                desktopUpdateProgress?.stage === "failed"
                  ? "Kollab is still available. Retry the update or download it from the release page."
                  : updateStatus === "disabled"
                  ? "Change kollabor.updates.check_enabled in your Kollab configuration."
                  : updateStatus === "available" && updateInfo?.release
                    ? `Kollab ${updateInfo.release.version} is available.`
                    : undefined
              }
              actions={desktopUpdateActive ? undefined : desktopUpdateProgress?.stage === "failed" ? (
                <>
                  {updateInfo?.release ? (
                    <a className="text-foreground underline underline-offset-2" href={updateInfo.release.url} target="_blank" rel="noreferrer">
                      Release page
                    </a>
                  ) : null}
                  <NoticeAction disabled={updateBusy} onClick={() => void applyAvailableUpdate()}>
                    Try update again
                  </NoticeAction>
                </>
              ) : updateStatus === "disabled" ? undefined : (
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 max-sm:basis-full">
                  <NoticeAction disabled={updateRetryBlocked || desktopUpdateActive} onClick={() => void retryUpdateCheck()}>
                    {updateCheckBusy ? "Checking…" : updateStatus === "failed" ? "Try Again" : "Check Again"}
                  </NoticeAction>
                  {updateStatus === "available" && updateInfo?.release ? (
                    <>
                      <a className="text-foreground underline underline-offset-2" href={updateInfo.release.url} target="_blank" rel="noreferrer">
                        Release notes
                      </a>
                      <NoticeAction disabled={updateBusy || desktopUpdateActive} onClick={() => void applyAvailableUpdate()}>
                        {updateBusy || desktopUpdateActive ? "Updating…" : "Update Now"}
                      </NoticeAction>
                      <NoticeAction disabled={updateBusy || desktopUpdateActive} onClick={remindUpdateNoticeLater}>
                        Remind me later
                      </NoticeAction>
                    </>
                  ) : null}
                </div>
              )}
              onDismiss={desktopUpdateActive ? undefined : () => {
                const version = updateInfo?.release?.version;
                // Only a release the passive check reported is closed for good. A failed desktop install
                // stays open to the next load, so Update Now is still there.
                if (updateStatus === "available" && version && !desktopUpdateProgress) {
                  setUpdateDismissFailure(null);
                  void api.dismissUpdate(version).then(hideUpdateNotice, () => {
                    setUpdateDismissFailure("Couldn’t save that this update is closed. Try again.");
                  });
                  return;
                }
                hideUpdateNotice();
              }}
            >
              {updateDismissFailure ? updateDismissFailure : desktopUpdateProgress?.stage === "failed"
                ? `Couldn’t update Kollab. ${desktopUpdateProgress.error ?? "Check the release page and try again."}`
                  : desktopUpdateProgress?.stage
                  ? desktopUpdateStageText[desktopUpdateProgress.stage]
                  : updateStatus === "available" ? "A Kollab update is available." : updateNoticeMessage}
            </NoticeBar>
          ) : null}
          {contextCompactionStatus ? (
            <NoticeBar urgent={isUrgentContextCompactionStatus(contextCompactionStatus.status)}>
              <strong className="text-foreground font-medium">
                {contextCompactionStatusTitle(contextCompactionStatus.status)}
              </strong>{" "}
              {contextCompactionStatus.message}
              {contextCompactionStatus.action ? (
                <>
                  {" "}
                  <span className="text-foreground font-medium">{contextCompactionStatus.action}</span>
                </>
              ) : null}
            </NoticeBar>
          ) : null}
          <PluginNotices />
          {activeSession && error ? (
            <NoticeBar urgent onDismiss={() => setError(null)}>
              {error}
            </NoticeBar>
          ) : null}
          {rooms.active ? (
            <Suspense fallback={<ViewLoading />}>
              <RoomChat key={rooms.active.id} room={rooms.active} api={api} sessions={sessions} agents={agents}
                liveAgents={liveAgents} network={network} onActivity={rooms.setActivity}
                onClose={returnToChat} onUpdate={rooms.update} onForget={rooms.forget}
                profiles={profiles} refreshSignal={refreshSignal} SessionButton={SessionControlsButton}
                onSessionUpdated={handleSessionUpdated} onOpenSettings={(target) => openProperties(target.session_id, "chat", target)}
                onManageProviders={() => openSettings({ tab: "providers" })}
                onSelect={(id) => { returnToChat(); setSessionView("chat"); void selectSession(id); }}
                renderViews={(target, shown, setView) => {
                  const agent = liveAgentOf(target, liveAgents);
                  const sessionId = target.session_id;
                  const restart = agentRestart?.sessionId === sessionId ? agentRestart : null;
                  return <MediaSessionProvider key={sessionId} api={api} sessionId={sessionId}>
                    <SessionViews session={target} shown={shown} setView={setView} refreshSignal={refreshSignal}
                      agentIsCurrent={Boolean(engineVersion && agent?.version === engineVersion)}
                      daemonNotice={{
                        notice: agentVersionNotice({ engineVersion, agent, restartAgents,
                          chatOutdated: outdatedChats.has(sessionId), chatName: target.identity || target.agent || "" }),
                        busy: Boolean(restart && !restart.failure), failure: restart?.failure ?? "",
                        waiting: restart?.waiting ?? false, tooOld: restart?.tooOld ?? false,
                        onRestart: () => void restartActiveAgent(sessionId),
                      }} />
                  </MediaSessionProvider>;
                }} />
            </Suspense>
          ) : activeSession?.halted ? (
            <>
              <ShellHeader className="flex min-h-12 shrink-0 items-center gap-2 px-3 lg:hidden">
                <SidebarTrigger className="-ml-1" />
                <span className="min-w-0 truncate text-sm font-semibold capitalize">{activeSession.name || activeSession.identity}</span>
              </ShellHeader>
              <WaiterChat line={activeSession.halted} onOpen={() => {
                api.haltFolder = activeSession.workspace ?? "";
                openSettings({ tab: "network", intent: "halt" });
              }} />
            </>
          ) : activeSession ? (
            // The voice room sits outside the chat: a chat's store changing does not stop it.
            <VoiceRoomProvider api={api} sessionId={activeSession.session_id}>
              <ChatSession key={activeSession.session_id} api={api} sessionId={activeSession.session_id} onOutdated={markChatOutdated}>
                <RuntimeShell
                  session={activeSession}
                  profiles={profiles}
                  agents={agents}
                  liveAgents={liveAgents}
                  agentIsCurrent={agentIsCurrent}
                  daemonNotice={daemonNotice}
                  remoteAgents={network.remote}
                  refreshSignal={refreshSignal}
                  supervisorEvents={supervisorEvents}
                  onSessionUpdated={handleSessionUpdated}
                  onOpenSettings={openSettings}
                  onOpenWelcome={openWelcomeGuide}
                  onHistoryCleared={refreshAfterClear}
                  onActivity={setActiveActivity}
                  eventActivity={eventActivity}
                  onOpenProperties={() => openProperties(activeSession.session_id)}
                  view={sessionView}
                  onViewChange={setSessionView}
                  locked={busy ? busyMessage || "Loading…" : ""}
                  composerNotice={knockCard}
                  knocks={knockCounts(network, activeSession.workspace)}
                />
              </ChatSession>
            </VoiceRoomProvider>
          ) : (
            <>
              <ShellHeader className="flex min-h-12 shrink-0 items-center gap-2 px-3 lg:hidden">
                <SidebarTrigger className="-ml-1" />
                <span className="text-muted-foreground text-sm">No session</span>
              </ShellHeader>
              {/* The next free gem greets here, as it will once its session starts. */}
              <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
                {nextGem ? (
                  <MascotAvatar
                    spot="greeting"
                    gem={nextGem.name}
                    avatar={nextGem.avatar}
                    displayName={nextGem.display_name}
                    folder={workspacePath.trim()}
                    caste={nextGem.caste}
                    color={nextGem.color}
                    state={busy ? "working" : "idle"}
                    live
                    animationPriority="active"
                    season="auto"
                    follow
                    size={112}
                    label={agentName(nextGem.name, nextGem.display_name)}
                  />
                ) : (
                  <KollabLogo glass className="text-foreground/80 mb-2 h-10 w-auto" />
                )}
                <h1 className="text-2xl font-semibold tracking-tight">
                  {nextGem ? agentName(nextGem.name, nextGem.display_name) : "Start a Session"}
                </h1>
                <HomeStart
                  error={[...new Set([error, folderError])].filter(Boolean).join(" ") || null}
                  busy={busy}
                  busyMessage={busyMessage}
                  modelLabel={selectedModelLabel}
                  providerReady={
                    startedFor === workspacePath.trim()
                      ? providerReady(profiles.find((profile) => profile.name === selectedProfile), selectedPick.model)
                      : undefined
                  }
                  onStart={() => void createSession()}
                  onAddProvider={() => openSettings({ tab: "providers", intent: "add_provider" })}
                >
                  <Button
                    type="button"
                    variant="outline"
                    data-testid="guided-setup-open"
                    onClick={openWelcomeGuide}
                    disabled={busy}
                  >
                    <Routing2Filled className="size-4" />
                    Guided Setup
                  </Button>
                </HomeStart>
              </div>
            </>
          )}
          </div>
        </SidebarInset>
      </SidebarProvider>
      </MediaViewerProvider>
      </MediaImageProvider>
      </AvatarImageProvider>
      </VoiceSetupContext.Provider>
    </GemAppearanceProvider>
    </PhoneAppSecurityBoundary>
  );
}
