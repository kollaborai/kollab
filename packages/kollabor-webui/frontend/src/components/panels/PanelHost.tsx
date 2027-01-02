import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ElementType } from "react";
import {
  ArrowCircleLeftFilled,
  CalendarFilled,
  FlagFilled,
  ComponentFilled,
  DocumentTextFilled,
  GlobalFilled,
  InfoCircleFilled,
  KeyFilled,
  Microphone2Filled,
  MobileFilled,
  NotificationFilled,
  PlayCircleFilled,
  RefreshFilled,
  Setting2Filled,
  Setting4Filled,
  TickCircleFilled,
  UserTagFilled,
} from "@aliimam/icons";
import type {
  AgentPoolEntry,
  EngineApi,
  PanelAction,
  PanelActionResult,
  PanelDescription,
  PanelField,
  PanelForm,
  PanelPoll,
  PanelReveal,
  PanelRow,
  Profile,
  Session,
} from "@/api";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { SheetContent } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { agentName } from "@/utils/session-display";
import { inPhoneApp, inStoreDemo } from "@/utils/page-route";
import { phoneAppLinkBridge } from "@/phonelink/loader/app-shell";
import { nativeNotifications } from "@/phonelink/notifications";
import { ApiError, SESSIONLESS_PANELS } from "@/api";
import { confirmedPayload } from "./confirm";
import { serializeDraft, type Draft } from "./FieldRenderer";
import { FormPanel } from "./FormPanel";
import { NetworkPanel, type NetworkSection } from "./NetworkPanel";
import { DeviceSettings } from "./DeviceSettings";
import { RemotePluginSettings } from "./RemotePluginSettings";
import { PickerList } from "./PickerList";
import { PromptsPage } from "@/components/prompts/PromptsPage";
import { PromptsApi } from "@/prompts-api";
import { PluginsSettings } from "@/plugins/settings";
import { SessionSettings } from "./SessionSettings";
import type { StudioFocus } from "@/components/gems/GemStudio";
import { AGENT_SETTINGS_TABS, type AgentSettingsTab } from "./AgentSettings";
import { AgentMcpServers, AgentPlugins } from "./AgentMcpServers";
import { AgentSkills } from "./AgentSkills";
import { AgentTypeAssignment } from "./AgentTypeAssignment";
import { AgentSystemPrompt } from "./AgentSystemPrompt";
import { AgentTools } from "./AgentTools";
import { AgentTypes } from "./AgentTypes";
import { ScopeToggle, SettingsShell } from "@/components/shell/SettingsShell";
import { PanelDialogSurface } from "./PanelDialogSurface";
import {
  sessionlessPanelName,
  sessionlessTabs,
} from "./panel-model";
import { GoalsSettings } from "./GoalsSettings";
import { PhoneLinkPanel } from "./PhoneLinkPanel";
import { BiometricSettingsPanel } from "./BiometricSettings";
import { NotificationSettingsPanel } from "./NotificationSettings";
import { CronJobsPanel } from "./CronJobsPanel";
import type { VoiceFace } from "./VoiceSetupPage";
import { WizardSteps, wizardValues } from "./WizardSteps";
import { useVoiceSetup } from "@/voice/setup-ring";
import {
  PANEL_NAME,
  SETTINGS_TABS,
  parseExpiry,
  pickerControlNeedsApply,
  settleControlSubmission,
  type PanelControlSubmission,
  type PanelIntent,
  type PanelTab,
  type SettingsIconKey,
  type SettingsTab,
} from "./panel-model";

const AgentAppearance = lazy(() =>
  import("@/components/gems/GemStudio").then((module) => ({ default: module.AgentAppearance })),
);
const Providers = lazy(() => import("./Providers").then((module) => ({ default: module.Providers })));
const VoiceSetupPage = lazy(() => import("./VoiceSetupPage"));
const VoiceSettingsPage = lazy(() => import("./VoiceSettingsPage"));

const SETTINGS_ICONS: Record<SettingsIconKey, ElementType<{ className?: string }>> = {
  "agent-types": UserTagFilled,
  "play-circle": PlayCircleFilled,
  "setting-2": Setting2Filled,
  sidebar: Setting4Filled,
  key: KeyFilled,
  global: GlobalFilled,
  mobile: MobileFilled,
  notification: NotificationFilled,
  "microphone-2": Microphone2Filled,
  component: ComponentFilled,
  "document-text": DocumentTextFilled,
  calendar: CalendarFilled,
  flag: FlagFilled,
};

type Message = { ok: boolean; text: string };
/** One screen on a tab's stack: the panel plus what the user has typed into it. */
type View = {
  panel: PanelDescription;
  draft: Draft;
  step: number;
  errors: Record<string, string>;
  message: Message | null;
};
type TabState = {
  status: "idle" | "loading" | "ready" | "error";
  views: View[];
  error: string | null;
};
type TabMap = Record<PanelTab, TabState>;
type Reveal = { tab: PanelTab; data: PanelReveal; expiresAt: number | null };
type Poll = {
  tab: PanelTab;
  name: string;
  action: string;
  payload: Record<string, unknown>;
  everyMs: number;
};

const toPoll = (tab: PanelTab, name: string, poll: PanelPoll): Poll => ({
  tab,
  name,
  action: poll.action,
  payload: poll.payload ?? {},
  everyMs: Math.max(500, (poll.every_s ?? 2) * 1000),
});

const IDLE: TabState = { status: "idle", views: [], error: null };
const freshTabs = (): TabMap => ({
  configuration: IDLE,
  network: IDLE,
  voice: IDLE,
  prompts: IDLE,
});
const newView = (panel: PanelDescription): View => ({
  panel,
  draft: {},
  step: 0,
  errors: {},
  message: null,
});
/**
 * What a form action sends as `changes`. A settings form sends only the edits.
 * An action form (it carries `context`, like a loadout) sends every editable
 * field, so accepting the prefilled defaults still reaches the daemon.
 */
function formChanges(panel: PanelForm, draft: Draft): Record<string, unknown> {
  const edits = serializeDraft(draft);
  if (!panel.context) return edits;
  const values: Record<string, unknown> = {};
  for (const section of panel.sections) {
    for (const field of section.fields) {
      if (field.type === "label" || !field.editable || field.secret) continue;
      if (field.value !== null && field.value !== undefined) {
        values[field.path] = field.value;
      }
    }
  }
  return { ...values, ...edits };
}
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : String(error);

/** A one-time secret with a countdown. Deliberately no copy button. */
function RevealCard({
  reveal,
  onDismiss,
}: {
  reveal: Reveal;
  onDismiss: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (reveal.expiresAt === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [reveal.expiresAt]);
  const left =
    reveal.expiresAt === null
      ? null
      : Math.max(0, Math.ceil((reveal.expiresAt - now) / 1000));
  const clock =
    left === null
      ? null
      : `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  return (
    <section
      aria-label={reveal.data.label}
      className="mx-4 mt-3 flex min-w-0 flex-col gap-2 rounded-lg bg-amber-500/10 p-3 sm:mx-6"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium">{reveal.data.label}</span>
        {clock ? (
          <span role="timer" className="text-xs tabular-nums">
            Expires in {clock}
          </span>
        ) : null}
      </div>
      <code className="block min-w-0 font-mono text-lg font-semibold tracking-wider break-all">
        {reveal.data.value}
      </code>
      <div className="flex items-center justify-between gap-2">
        <span className="text-muted-foreground text-xs break-words">
          {reveal.data.status || "Shown once. Closing this window removes it."}
        </span>
        <Button type="button" size="xs" variant="outline" onClick={onDismiss}>
          Done
        </Button>
      </div>
    </section>
  );
}

// Custom settings areas own their data. Only the generic panels use the daemon stack.
function isDaemonPanel(tab: SettingsTab): tab is Exclude<PanelTab, "prompts"> {
  return tab !== "prompts" && Object.hasOwn(PANEL_NAME, tab);
}

/**
 * Settings: the Session form plus one tab per daemon panel. All open state is
 * owned by the caller, so every entry point (both Settings buttons, the
 * composer) calls the same setter. The daemon owns the screens; this renders
 * whatever `describe()` returns and re-renders from each action's response.
 */
export function PanelHost({
  api: engineApi,
  session,
  displayName,
  profiles,
  open,
  onOpenChange,
  tab,
  onTabChange,
  sidebarSettingsRef,
  intent,
  settingsJump,
  onChanged,
  onProfilesChanged,
  onSessionUpdated,
  mode = "app",
  onModeChange,
  agentTab = "session",
  onAgentTabChange,
  onOpenDeviceAgent,
  onOpenDeviceApp,
  appearance,
  onOpenStudio,
  hub,
  face,
}: {
  api: EngineApi;
  session: Session;
  /** The session's agent by its persona name, when it has one. */
  displayName?: string;
  profiles: Profile[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tab: SettingsTab;
  onTabChange: (tab: SettingsTab) => void;
  sidebarSettingsRef?: (node: HTMLDivElement | null) => void;
  intent: { action: PanelIntent; nonce: number } | null;
  /** Bumped when Settings opens on a named screen (#2671). */
  settingsJump?: number;
  /** An action changed something other views show (profile, model, session). */
  onChanged: () => void;
  /** The Profile list changed (Providers): the app reloads its Profiles. */
  onProfilesChanged?: () => void;
  onSessionUpdated: (session: Session) => void;
  mode?: "app" | "agent";
  onModeChange?: (mode: "app" | "agent") => void;
  agentTab?: AgentSettingsTab;
  onAgentTabChange?: (tab: AgentSettingsTab) => void;
  onOpenDeviceAgent?: (session: Session) => void;
  onOpenDeviceApp?: (session: Session | null) => void;
  appearance?: { agents: readonly AgentPoolEntry[]; focus: StudioFocus; onOpenStudio?: () => void };
  onOpenStudio?: () => void;
  hub?: { on: boolean | null; set: (enabled: boolean) => Promise<void> };
  /** Who shows how a voice sounds. */
  face?: VoiceFace;
}) {
  const isMobile = useIsMobile();
  const notifications = useMemo(() => nativeNotifications(), []);
  const [notificationsAvailable, setNotificationsAvailable] = useState(Boolean(notifications && !notifications.available));
  useEffect(() => { void notifications?.available?.().then(setNotificationsAvailable, () => undefined); }, [notifications]);
  const sessionId = session.session_id;
  const api = useMemo(() => mode === "app" && session.device
    ? engineApi.remoteDeviceSettings(sessionId) : engineApi, [engineApi, mode, session.device, sessionId]);
  const settingsApi = useMemo(() => session.device ? engineApi.remoteAgentSettings(sessionId) : engineApi, [engineApi, session.device, sessionId]);
  const [deviceAccess, setDeviceAccess] = useState<{ sessionId: string; allowed: boolean | null }>();
  const [deviceProfiles, setDeviceProfiles] = useState<{ sessionId: string; profiles: Profile[] }>();
  const remoteReadOnly = Boolean(session.device) && (deviceAccess?.sessionId !== sessionId || !deviceAccess.allowed);
  useEffect(() => {
    if (!open || !session.device) return;
    let current = true;
    void engineApi.remoteAgentSettingsAccess(sessionId).then(({ remote_edits }) => {
      if (current) setDeviceAccess({ sessionId, allowed: remote_edits });
    }).catch(() => {
      if (current) setDeviceAccess({ sessionId, allowed: null });
    });
    if ((agentTab === "session" && mode === "agent") || (tab === "goals" && mode === "app")) {
      void settingsApi.listProfiles().then(({ profiles }) => {
        if (current) setDeviceProfiles({ sessionId, profiles });
      }).catch(() => {
        if (current) setDeviceProfiles({ sessionId, profiles: [] });
      });
    }
    return () => { current = false; };
  }, [agentTab, engineApi, mode, open, session.device, sessionId, settingsApi, tab]);
  const targetProfiles = session.device
    ? (deviceProfiles?.sessionId === sessionId ? deviceProfiles.profiles : [])
    : profiles;
  const deviceAccessMessage = session.device && deviceAccess?.sessionId === sessionId
    ? deviceAccess.allowed === null ? "Couldn't check remote edit access."
      : deviceAccess.allowed ? null : "Read-only from this device"
    : null;

  // the session-less halt panels (SESSIONLESS_PANELS) ask about this chat's folder
  if (session.workspace && !session.device) engineApi.haltFolder = session.workspace;
  // The Prompts tab renders fully client-side against the prompt-section API.
  const promptsApi = useMemo(() => new PromptsApi(api), [api]);
  const [tabs, setTabs] = useState<TabMap>(freshTabs);
  const [busy, setBusy] = useState(false);
  const [pluginDraftCount, setPluginDraftCount] = useState(0);
  const [reveal, setReveal] = useState<Reveal | null>(null);
  const [poll, setPoll] = useState<Poll | null>(null);
  const [networkSection, setNetworkSection] = useState<Exclude<NetworkSection, "knocks">>("overview");
  // Bumped on close: answers that arrive for an older window are dropped.
  const epoch = useRef(0);
  const inflight = useRef<Partial<Record<PanelTab, Promise<void>>>>({});
  const openingKnocks = useRef<Promise<void> | null>(null);
  const busyRef = useRef(false);
  const networkAccessRefreshGeneration = useRef(0);
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;
  const previousSessionId = useRef(sessionId);
  const networkAccessVisible = useRef({ open, tab, section: networkSection });
  networkAccessVisible.current = { open, tab, section: networkSection };
  const consumed = useRef(0);
  const onChangedRef = useRef(onChanged);
  useEffect(() => {
    onChangedRef.current = onChanged;
  });

  // A new issuer session owns a new set of panels, drafts and pending reads.
  useEffect(() => {
    if (previousSessionId.current === sessionId) return;
    previousSessionId.current = sessionId;
    epoch.current += 1;
    inflight.current = {};
    openingKnocks.current = null;
    networkAccessRefreshGeneration.current += 1;
    busyRef.current = false;
    setTabs(freshTabs());
    setReveal(null);
    setPoll(null);
    setBusy(false);
    setNetworkSection("overview");
  }, [sessionId]);

  const patchTab = useCallback(
    (target: PanelTab, change: (state: TabState) => TabState) =>
      setTabs((current) => ({ ...current, [target]: change(current[target]) })),
    [],
  );
  const patchTop = useCallback(
    (target: PanelTab, change: (view: View) => View) =>
      patchTab(target, (state) =>
        state.views.length
          ? {
              ...state,
              views: [
                ...state.views.slice(0, -1),
                change(state.views[state.views.length - 1]),
              ],
            }
          : state,
      ),
    [patchTab],
  );

  const loadRoot = useCallback(
    (target: PanelTab): Promise<void> => {
      const running = inflight.current[target];
      if (running) return running;
      const mine = epoch.current;
      patchTab(target, (state) => ({ ...state, status: "loading", error: null }));
      const job: Promise<void> = api
        // No chat open: a halted folder opens on Halt and Resume; other areas
        // use their sessionless route when the engine supports one.
        .getPanel(sessionId, sessionId ? PANEL_NAME[target] : sessionlessPanelName(target, session.workspace ?? ""))
        .then(
          (panel) => {
            if (mine !== epoch.current || sessionIdRef.current !== sessionId) return;
            patchTab(target, () => ({
              status: "ready",
              views: [newView(panel)],
              error: null,
            }));
            // Work that went on while this panel was closed.
            if (panel.poll) setPoll(toPoll(target, panel.panel, panel.poll));
          },
          (error) => {
            if (mine !== epoch.current || sessionIdRef.current !== sessionId) return;
            patchTab(target, () => ({
              status: "error",
              views: [],
              error: errorText(error),
            }));
          },
        )
        .finally(() => {
          if (inflight.current[target] === job) delete inflight.current[target];
        });
      inflight.current[target] = job;
      return job;
    },
    [api, sessionId, patchTab],
  );

  // Voice is about the computer behind this page, whichever chat is open (#3638). It shows its first setup until that is
  // done and closed (#2976), or why no computer hears and speaks for this one. Runs On lies behind it (#904).
  const voice = useVoiceSetup();
  const voiceSetup = voice.setup;
  const hasVoice = !!voice.status;
  const setsUpVoice = !voice.runsOn && (voice.page || voice.status?.state !== "ready");
  useEffect(() => (tab === "voice" ? () => voiceSetup?.leaveComputers() : undefined), [tab, voiceSetup]);

  // Fetch a tab the first time it is shown.
  useEffect(() => {
    if (open && isDaemonPanel(tab) && !(tab === "voice" && hasVoice) && tabs[tab].status === "idle") {
      void loadRoot(tab);
    }
  }, [open, tab, tabs, loadRoot, hasVoice]);

  // Closing drops everything: drafts, join codes, polls, in-flight answers.
  useEffect(() => {
    if (open) return;
    epoch.current += 1;
    inflight.current = {};
    openingKnocks.current = null;
    busyRef.current = false;
    networkAccessRefreshGeneration.current += 1;
    setTabs(freshTabs());
    setReveal(null);
    setPoll(null);
    setBusy(false);
    setNetworkSection("overview");
  }, [open]);

  // Access uses the issuer's connect panel. Refresh sequentially only while
  // that section is visible, retaining drafts and the one-time code reveal.
  useEffect(() => {
    const network = tabs.network;
    const top = network.views[network.views.length - 1];
    if (
      !open || tab !== "network" || networkSection !== "access" ||
      network.status !== "ready" || top?.panel.panel !== "connect" ||
      top.panel.kind !== "picker"
    ) return;

    let cancelled = false;
    let timer: number | undefined;
    const refreshAccess = async () => {
      if (cancelled) return;
      if (busyRef.current) {
        timer = window.setTimeout(() => void refreshAccess(), 2000);
        return;
      }
      const requestSession = sessionId;
      const requestEpoch = epoch.current;
      const requestGeneration = networkAccessRefreshGeneration.current;
      try {
        const panel = await api.getPanel(requestSession, "connect");
        const visible = networkAccessVisible.current;
        if (
          cancelled || requestEpoch !== epoch.current ||
          requestSession !== sessionIdRef.current ||
          requestGeneration !== networkAccessRefreshGeneration.current ||
          !visible.open || visible.tab !== "network" || visible.section !== "access" ||
          panel.panel !== "connect" || panel.kind !== "picker"
        ) return;
        patchTab("network", (state) => {
          const index = state.views.findIndex((view) => view.panel.panel === "connect" && view.panel.kind === "picker");
          if (index < 0) return state;
          const views = state.views.slice();
          views[index] = { ...views[index], panel };
          return { ...state, views };
        });
      } catch (error) {
        const visible = networkAccessVisible.current;
        if (
          !cancelled && requestEpoch === epoch.current &&
          requestSession === sessionIdRef.current &&
          requestGeneration === networkAccessRefreshGeneration.current &&
          visible.open && visible.tab === "network" && visible.section === "access"
        ) {
          patchTop("network", (view) => ({
            ...view,
            message: { ok: false, text: errorText(error) },
          }));
        }
      } finally {
        if (!cancelled) timer = window.setTimeout(() => void refreshAccess(), 2000);
      }
    };
    timer = window.setTimeout(() => void refreshAccess(), 2000);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [api, open, tab, networkSection, sessionId, tabs.network, patchTab, patchTop]);

  // Knocks ring for five minutes: keep the open Knocks view current (#3037).
  const knocksOpen = open && tab === "network" &&
    tabs.network.views[tabs.network.views.length - 1]?.panel.panel === "connect-knocks";
  useEffect(() => {
    if (!knocksOpen) return;
    let cancelled = false;
    let timer: number | undefined;
    const refreshKnocks = async () => {
      if (cancelled) return;
      const mine = epoch.current;
      try {
        if (!busyRef.current) {
          const panel = await api.getPanel(sessionId, "connect-knocks");
          if (!cancelled && mine === epoch.current && panel.panel === "connect-knocks") {
            patchTab("network", (state) => {
              const top = state.views[state.views.length - 1];
              if (top?.panel.panel !== "connect-knocks") return state;
              return { ...state, views: [...state.views.slice(0, -1), { ...top, panel }] };
            });
          }
        }
      } catch {
        // The refresh button shows the error; a missed tick just waits for the next.
      } finally {
        if (!cancelled) timer = window.setTimeout(() => void refreshKnocks(), 2000);
      }
    };
    timer = window.setTimeout(() => void refreshKnocks(), 2000);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [api, knocksOpen, sessionId, patchTab]);

  // A join code disappears when it expires.
  useEffect(() => {
    if (!reveal || reveal.expiresAt === null) return;
    const timer = window.setTimeout(
      () => setReveal(null),
      Math.max(0, reveal.expiresAt - Date.now()),
    );
    return () => window.clearTimeout(timer);
  }, [reveal]);

  const applyResult = useCallback(
    (
      target: PanelTab,
      name: string,
      result: PanelActionResult,
      reset: boolean,
      submitted?: PanelControlSubmission,
    ) => {
      const message: Message | null = result.message
        ? { ok: result.ok, text: result.message }
        : result.ok
          ? null
          : { ok: false, text: "That did not work." };
      patchTab(target, (state) => {
        if (!state.views.length) return state;
        const views = state.views.slice();
        const top = views[views.length - 1];
        const settled = submitted ? settleControlSubmission(top, submitted, result) : null;
        const errors = settled?.errors ?? result.errors ?? {};
        let step = top.step;
        if (!result.ok && top.panel.kind === "wizard") {
          // Show the first step that has a rejected field.
          const bad = top.panel.steps.findIndex((s) =>
            s.fields.some((f) => f.path in errors),
          );
          if (bad >= 0) step = bad;
        }
        views[views.length - 1] = {
          ...top,
          panel: result.panel ?? top.panel,
          draft: settled?.draft ?? (result.ok && reset ? {} : top.draft),
          step: result.ok && reset ? 0 : step,
          errors,
          message,
        };
        if (result.open) views.push(newView(result.open));
        return { ...state, views };
      });
      if (result.reveal) {
        setReveal({
          tab: target,
          data: result.reveal,
          expiresAt: parseExpiry(result.reveal.expires_at),
        });
      }
      const next = result.poll ?? result.panel?.poll ?? null;
      setPoll(next ? toPoll(target, name, next) : null);
      if (result.ok && !next) onChangedRef.current();
    },
    [patchTab],
  );

  const runAction = useCallback(
    async (
      target: PanelTab,
      name: string,
      action: string,
      payload: Record<string, unknown> = {},
      opts: { reset?: boolean; poll?: boolean; submitted?: PanelControlSubmission } = {},
    ) => {
      const mine = epoch.current;
      if (!opts.poll) {
        if (target === "network" && name === "connect") {
          networkAccessRefreshGeneration.current += 1;
        }
        busyRef.current = true;
        setBusy(true);
      }
      try {
        const result = await api.panelAction(sessionId, name, action, payload);
        if (mine !== epoch.current) return;
        applyResult(target, name, result, Boolean(opts.reset), opts.submitted);
        if (result.ok && !result.panel && !result.open && !result.poll) {
          // No fresh screen came back; ask for one so nothing shows stale.
          const fresh = await api.getPanel(sessionId, name);
          if (mine === epoch.current) {
            patchTop(target, (view) => ({ ...view, panel: fresh }));
          }
        }
      } catch (error) {
        if (mine !== epoch.current) return;
        patchTop(target, (view) => ({
          ...view,
          ...(opts.submitted
            ? settleControlSubmission(view, opts.submitted, { ok: false, message: errorText(error) })
            : { errors: {} }),
          message: { ok: false, text: errorText(error) },
        }));
        // The work goes on when one answer is lost (a busy daemon), so ask again.
        const lost = opts.poll && !(error instanceof ApiError && error.status < 500);
        setPoll((now) => (lost && now ? { ...now } : null));
      } finally {
        if (!opts.poll && mine === epoch.current) {
          busyRef.current = false;
          setBusy(false);
        }
      }
    },
    [api, sessionId, applyResult, patchTop],
  );

  // Re-send a poll action until a response stops asking for another round.
  useEffect(() => {
    if (!open || !poll) return;
    const timer = window.setTimeout(
      () =>
        void runAction(poll.tab, poll.name, poll.action, poll.payload, {
          poll: true,
        }),
      poll.everyMs,
    );
    return () => window.clearTimeout(timer);
  }, [open, poll, runAction]);

  // `/connect code` and `/connect knocks`: run once the Network tab is ready.
  const networkReady = tabs.network.status === "ready";
  useEffect(() => {
    if (!open || !intent || intent.action === "add_provider" || consumed.current === intent.nonce) return;
    if (tab !== "network" || !networkReady) return;
    consumed.current = intent.nonce;
    const pushed = intent.action === "halt" ? "connect-halt" : "connect-knocks";
    if (pushed === "connect-halt" && !sessionId) return; // already the root
    if (intent.action === "new_code") {
      setNetworkSection("access");
      setReveal(null);
      patchTab("network", (state) => ({
        ...state,
        views: state.views[state.views.length - 1]?.panel.panel === "connect-knocks"
          ? state.views.slice(0, -1)
          : state.views,
      }));
      void runAction("network", "connect", "new_code");
    } else {
      setReveal(null);
      const mine = epoch.current;
      void api.getPanel(sessionId, pushed).then(
        (panel) => {
          if (mine !== epoch.current) return;
          patchTab("network", (state) => ({
            ...state,
            views: state.views[state.views.length - 1]?.panel.panel === pushed
              ? [...state.views.slice(0, -1), newView(panel)]
              : [...state.views, newView(panel)],
          }));
        },
        (error) => {
          if (mine !== epoch.current) return;
          patchTop("network", (view) => ({
            ...view,
            message: { ok: false, text: errorText(error) },
          }));
        },
      );
    }
  }, [open, intent, tab, networkReady, api, sessionId, runAction, patchTab, patchTop]);

  const dirtyCount = Object.values(tabs).reduce(
    (total, state) =>
      total +
      state.views.reduce((n, view) => n + Object.keys(view.draft).length, 0),
    pluginDraftCount,
  );
  const handleOpenChange = (next: boolean) => {
    if (
      !next &&
      dirtyCount > 0 &&
      !window.confirm(
        `Discard ${dirtyCount} unsaved change${dirtyCount === 1 ? "" : "s"}?`,
      )
    ) {
      return;
    }
    onOpenChange(next);
  };
  const changeTab = (next: string) => {
    setReveal(null);
    onTabChange(next as SettingsTab);
  };

  const state = isDaemonPanel(tab) ? tabs[tab] : null;
  const top = state?.views[state.views.length - 1];
  const message = top?.message ?? null;

  const refresh = async () => {
    if (!isDaemonPanel(tab)) return;
    if (tab === "network" && top?.panel.panel === "connect-knocks") {
      const mine = epoch.current;
      setBusy(true);
      try {
        const panel = await api.getPanel(sessionId, top.panel.panel);
        if (mine === epoch.current) {
          patchTop("network", (view) => ({ ...view, panel, errors: {}, message: null }));
        }
      } catch (error) {
        if (mine === epoch.current) {
          patchTop("network", (view) => ({ ...view, message: { ok: false, text: errorText(error) } }));
        }
      } finally {
        if (mine === epoch.current) setBusy(false);
      }
      return;
    }
    if (
      dirtyCount > 0 &&
      !window.confirm("Reloading discards your unsaved changes. Continue?")
    ) {
      return;
    }
    patchTab(tab, () => IDLE);
  };
  const back = () => {
    if (!isDaemonPanel(tab)) return;
    setReveal(null);
    patchTab(tab, (current) => ({
      ...current,
      views: current.views.slice(0, -1),
    }));
  };

  const changeNetworkSection = (next: NetworkSection) => {
    // Pointer activation and focus can both arrive before busy re-renders.
    if (busy || openingKnocks.current) return;
    setReveal(null);
    if (next === "knocks") {
      if (top?.panel.panel !== "connect-knocks") {
        const request = runAction("network", "connect", "knocks");
        openingKnocks.current = request;
        void request.finally(() => {
          if (openingKnocks.current === request) openingKnocks.current = null;
        });
      }
      return;
    }
    setNetworkSection(next);
    patchTab("network", (current) => current.views[current.views.length - 1]?.panel.panel === "connect-knocks"
      ? { ...current, views: current.views.slice(0, -1) }
      : current);
  };

  const panelBody = () => {
    if (!state || !isDaemonPanel(tab)) return null;
    if (state.status === "error") {
      return (
        <div className="flex flex-col items-start gap-3 px-4 py-4 sm:px-6">
          <p role="alert" className="text-destructive text-sm break-words">
            {state.error}
          </p>
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => patchTab(tab, () => IDLE)}
          >
            Try Again
          </Button>
        </div>
      );
    }
    if (!top) {
      return (
        <div className="flex flex-col gap-3 px-4 py-4 sm:px-6" aria-busy="true">
          <Skeleton className="h-9 w-full" />
          <Skeleton className="h-9 w-full" />
          <Skeleton className="h-9 w-2/3" />
        </div>
      );
    }
    const name = top.panel.panel;
    const panel = top.panel;
    const root = tab === "network"
      ? state.views.find((view) => view.panel.panel === "connect" && view.panel.kind === "picker")?.panel
      : undefined;
    const networkRoot = root?.kind === "picker" ? root : undefined;
    const networkPicker = Boolean(networkRoot && panel.kind === "picker" && (name === "connect" || name === "connect-knocks"));
    const networkKnocksTab = networkPicker && name === "connect-knocks" && state.views.length === 2;
    // Halt, resume and revoke actions reach this point only after the person's second press (confirm.ts).
    const sure = (action: PanelAction, payload: Record<string, unknown> = {}) =>
      confirmedPayload(SESSIONLESS_PANELS.has(name), action.confirm, payload);
    const onRowAction = (action: PanelAction, row: PanelRow) =>
      void runAction(
        tab,
        name,
        action.id,
        sure(action, {
          id: row.id,
          ...(action.payload_key ? { [action.payload_key]: row.id } : {}),
        }),
      );
    const onToolbarAction = (action: PanelAction) => void runAction(tab, name, action.id, sure(action));
    const onControlChange = (field: PanelField, value: unknown, resetDraft = false) =>
      void runAction(tab, name, field.action || field.path, { [field.path]: value }, {
        reset: resetDraft,
        ...(pickerControlNeedsApply(name, field) ? { submitted: { path: field.path, value } } : {}),
      });
    return (
      <>
        {state.views.length === 1 || networkKnocksTab ? (
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            disabled={busy}
            onClick={refresh}
            aria-label="Refresh"
            title="Refresh"
            className="text-muted-foreground hover:text-foreground absolute top-2.5 right-12 z-10"
          >
            <RefreshFilled className="size-4" />
          </Button>
        ) : null}
        {state.views.length > 1 && !networkKnocksTab ? (
        <div className="flex shrink-0 items-center gap-2 px-4 pt-3 sm:px-6">
          {state.views.length > 1 && !networkKnocksTab ? (
            <Button
              type="button"
              size="xs"
              variant="ghost"
              disabled={busy}
              onClick={back}
            >
              <ArrowCircleLeftFilled />
              Back
            </Button>
          ) : null}
          {state.views.length > 1 ? <h3 className="min-w-0 flex-1 truncate text-sm font-semibold">
            {networkPicker && networkRoot ? networkRoot.title : panel.title}
          </h3> : <span className="min-w-0 flex-1" />}
        </div>
        ) : null}
        {message ? (
          <div
            role="status"
            className={cn(
              "mx-4 mt-3 flex min-w-0 items-start gap-2 rounded-md px-3 py-2 text-sm sm:mx-6",
              message.ok
                ? "bg-highlight/10 text-highlight"
                : "bg-destructive/10 text-destructive",
            )}
          >
            {message.ok ? (
              <TickCircleFilled className="mt-0.5 size-4 shrink-0" />
            ) : (
              <InfoCircleFilled className="mt-0.5 size-4 shrink-0" />
            )}
            <span className="min-w-0 break-words">{message.text}</span>
          </div>
        ) : null}
        {reveal && reveal.tab === tab ? (
          <RevealCard reveal={reveal} onDismiss={() => setReveal(null)} />
        ) : null}
        {panel.kind === "form" ? (
          <FormPanel
            panel={panel}
            draft={top.draft}
            errors={top.errors}
            busy={busy}
            onDraftChange={(draft) => patchTop(tab, (view) => ({ ...view, draft }))}
            onFieldAction={onToolbarAction}
            onAction={(action, target) =>
              void runAction(
                tab,
                name,
                action.id,
                sure(action, {
                  changes: formChanges(panel, top.draft),
                  ...(target ? { target } : {}),
                  ...(panel.context ? { context: panel.context } : {}),
                }),
                { reset: true },
              )
            }
          />
        ) : panel.kind === "picker" ? (
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3 sm:px-6">
            {networkPicker && networkRoot ? (
              <NetworkPanel
                panel={panel}
                rootPanel={networkRoot}
                section={name === "connect-knocks" ? "knocks" : networkSection}
                draft={top.draft}
                errors={top.errors}
                busy={busy}
                showRequests={!session.device}
                devices={networkSection === "devices" && name !== "connect-knocks"
                  ? <DeviceSettings api={engineApi} onOpenAgent={onOpenDeviceAgent} onOpenApp={onOpenDeviceApp} />
                  : <span />}
                onSectionChange={changeNetworkSection}
                onDraftChange={(draft) => patchTop(tab, (view) => ({ ...view, draft }))}
                onRowAction={onRowAction}
                onToolbarAction={onToolbarAction}
                onControlChange={onControlChange}
              />
            ) : (
              <PickerList
                panel={panel}
                draft={top.draft}
                onDraftChange={(draft) => patchTop(tab, (view) => ({ ...view, draft }))}
                busy={busy}
                errors={top.errors}
                onRowAction={onRowAction}
                onToolbarAction={onToolbarAction}
                onControlChange={onControlChange}
              />
            )}
          </div>
        ) : panel.kind === "wizard" ? (
          <WizardSteps
            panel={panel}
            draft={top.draft}
            step={top.step}
            errors={top.errors}
            busy={busy}
            onDraftChange={(draft) => {
              patchTop(tab, (view) => ({ ...view, draft }));
            }}
            onStepChange={(step) => {
              patchTop(tab, (view) => ({ ...view, step }));
            }}
            onAction={(action, step) => {
              const request = runAction(
                tab,
                name,
                action.id,
                {
                  values: wizardValues(panel, top.draft),
                  step: step.id,
                  ...(panel.context?.oauth_flow_id
                    ? {
                        oauth_flow_id: panel.context.oauth_flow_id,
                        flow_id: panel.context.oauth_flow_id,
                      }
                    : {}),
                },
                { reset: action.id === "finish" },
              );
              if (action.id === "oauth_cancel") {
                void request.then(() =>
                  patchTop(tab, (view) => ({ ...view, step: 0 })),
                );
              }
            }}
          />
        ) : (
          <p className="text-muted-foreground px-4 py-4 text-sm sm:px-6">
            This screen type is not supported by this version of the web UI.
          </p>
        )}
      </>
    );
  };

  const scope = <ScopeToggle options={[{ id: "app", label: "App Settings" }, { id: "agent", label: "Agent Settings" }] as const} value={mode} onChange={(next) => onModeChange?.(next)} />;
  const hasSkillTarget = !!session.agent && !!session.workspace;
  const hasToolTarget = !!session.agent && !!session.workspace;
  const hasAgentTypeTarget = !!session.agent && !!session.workspace;
  const agentAreas = appearance
    ? AGENT_SETTINGS_TABS.filter((area) => (area.id !== "skills" || hasSkillTarget) && (area.id !== "tools" || hasToolTarget) && (area.id !== "agent-type" || hasAgentTypeTarget) && (area.id !== "system-prompt" || hasAgentTypeTarget))
    : AGENT_SETTINGS_TABS.filter((area) => area.id !== "appearance" && (area.id !== "skills" || hasSkillTarget) && (area.id !== "tools" || hasToolTarget) && (area.id !== "agent-type" || hasAgentTypeTarget) && (area.id !== "system-prompt" || hasAgentTypeTarget));
  const shownAgentTab = agentTab === "appearance" && !appearance
    ? "session"
    : agentTab === "tools" && !hasToolTarget
      ? "session"
    : agentTab === "skills" && !hasSkillTarget
      ? "session"
      : agentTab === "agent-type" && !hasAgentTypeTarget
        ? "session"
      : agentTab === "system-prompt" && !hasAgentTypeTarget
        ? "session"
      : agentTab;
  const agentContent = (
    <SettingsShell areas={agentAreas} selected={shownAgentTab} onSelect={(next) => onAgentTabChange?.(next)} jump={settingsJump}
      title={<DialogTitle className="text-[15px] leading-none font-semibold">Settings</DialogTitle>}
      scope={scope}
      caption={<DialogDescription className="truncate text-xs">For {session.identity ? agentName(session.identity, displayName) : "Agent"}{session.device ? ` on ${session.device}` : ""}</DialogDescription>}>
      {deviceAccessMessage
        ? <p role="status" className="text-muted-foreground px-4 pb-2 text-sm sm:px-6">{deviceAccessMessage}</p> : null}
      {shownAgentTab === "tools" && hasToolTarget ? (
        <div role="tabpanel" aria-label="Tools" className="flex min-h-0 flex-1 flex-col">
          <AgentTools readOnly={remoteReadOnly} key={sessionId} api={settingsApi} agent={session.agent!} workspace={session.workspace!} displayName={displayName || session.identity || "Agent"} />
        </div>
      ) : shownAgentTab === "skills" && hasSkillTarget ? (
        <div role="tabpanel" aria-label="Skills" className="flex min-h-0 flex-1 flex-col">
          <AgentSkills readOnly={remoteReadOnly} key={sessionId} api={settingsApi} agent={session.agent!} workspace={session.workspace!} />
        </div>
      ) : shownAgentTab === "mcp-servers" ? (
        <div role="tabpanel" aria-label="MCP Servers" className="flex min-h-0 flex-1 flex-col">
          <AgentMcpServers api={api} sessionId={sessionId} />
        </div>
      ) : shownAgentTab === "plugins" ? (
        <div role="tabpanel" aria-label="Plugins" className="flex min-h-0 flex-1 flex-col">
          <AgentPlugins />
        </div>
      ) : shownAgentTab === "agent-type" && hasAgentTypeTarget ? (
        <div role="tabpanel" aria-label="Agent Type" className="flex min-h-0 flex-1 flex-col">
          <AgentTypeAssignment readOnly={remoteReadOnly} key={sessionId} api={settingsApi} agent={session.agent!} agentName={session.identity ? agentName(session.identity, displayName) : "Agent"} workspace={session.workspace!} />
        </div>
      ) : shownAgentTab === "system-prompt" && hasAgentTypeTarget ? (
        <div role="tabpanel" aria-label="System Prompt" className="flex min-h-0 flex-1 flex-col">
          <AgentSystemPrompt readOnly={remoteReadOnly} key={sessionId} api={settingsApi} bundleApi={engineApi} agent={session.agent!} workspace={session.workspace!} remote={Boolean(session.device)} onAgentTypeTab={(next) => onAgentTabChange?.(next)} />
        </div>
      ) : shownAgentTab === "appearance" && appearance ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden"><Suspense fallback={null}><AgentAppearance agents={appearance.agents} focus={appearance.focus} onDone={() => onOpenChange(false)} onOpenStudio={appearance.onOpenStudio} /></Suspense></div>
      ) : (
        <div role="tabpanel" aria-label="Session" className="flex min-h-0 flex-1 flex-col">
          {onOpenStudio ? (
            <div className="flex shrink-0 justify-end border-b px-4 py-3">
              <Button type="button" variant="outline" onClick={onOpenStudio}>Open Gem Studio</Button>
            </div>
          ) : null}
          {sessionId ? <SessionSettings readOnly={remoteReadOnly} api={api} session={session} displayName={displayName} profiles={targetProfiles} onSessionUpdated={onSessionUpdated} hub={hub} /> : null}
        </div>
      )}
    </SettingsShell>
  );

  const storePhoneApp = inPhoneApp(window.location.pathname) && Boolean(phoneAppLinkBridge());
  const appAreas = SETTINGS_TABS.filter((item) =>
    item.id === "security" || item.id === "notifications"
      ? __KOLLAB_STORE_BUILD__ && !session.device && (item.id === "security" || notificationsAvailable)
      : item.id !== "session" && (
        sessionId ||
        sessionlessTabs(!!session.workspace).includes(item.id) ||
        (item.id === "voice" && hasVoice) ||
        (storePhoneApp && !session.device && item.id === "phonelink")
      ),
  ).map((item) => ({
    ...item,
    ...(storePhoneApp && item.id === "phonelink"
      ? { label: "Computers", scope: "Computers paired with this phone" }
      : {}),
    icon: SETTINGS_ICONS[item.icon],
  }));
  const selectedAppArea = appAreas.some((item) => item.id === tab) ? tab : appAreas[0]?.id ?? "configuration";
  const selectedAppAreaLabel = appAreas.find((item) => item.id === selectedAppArea)?.label ?? selectedAppArea;
  // The store demo has no computer behind it, so a page that reads one would only show errors (#3362).
  const demoNeedsComputer = inStoreDemo(window.location.search) &&
    !["agent-types", "sidebar", "security"].includes(selectedAppArea);
  const appContent = demoNeedsComputer ? (
    <p className="text-muted-foreground px-4 py-4 text-sm sm:px-6">Pair a computer to use {selectedAppAreaLabel}.</p>
  ) : selectedAppArea === "sidebar" ? (
    <div ref={sidebarSettingsRef} className="flex min-h-0 flex-1 flex-col" />
  ) : selectedAppArea === "notifications" ? (
    notifications && <NotificationSettingsPanel api={api} native={notifications} />
  ) : selectedAppArea === "security" ? (
    <BiometricSettingsPanel />
  ) : selectedAppArea === "agent-types" ? (
    <AgentTypes readOnly={remoteReadOnly} api={settingsApi} workspace={session.workspace ?? ""} />
  ) : selectedAppArea === "voice" && hasVoice ? (
    <Suspense fallback={null}>
      {setsUpVoice ? <VoiceSetupPage face={face} onClose={() => handleOpenChange(false)} />
        : <VoiceSettingsPage api={engineApi} runsOn={voice.runsOn} onNetwork={() => changeTab("network")} onProviders={session.device ? null : () => changeTab("providers")} />}
    </Suspense>
  ) : selectedAppArea === "providers" ? (
    <Suspense fallback={null}><Providers api={api} remote={!!session.device} readOnly={remoteReadOnly} onProfilesChanged={onProfilesChanged} addProviderRequest={!session.device && intent?.action === "add_provider" ? intent.nonce : undefined} /></Suspense>
  ) : selectedAppArea === "prompts" ? (
    sessionId ? <PromptsPage api={promptsApi} readOnly={remoteReadOnly} /> : <p className="text-muted-foreground px-4 py-4 text-sm sm:px-6">Prompts load through a running agent. Open one from the sidebar to edit them.</p>
  ) : selectedAppArea === "plugins" ? (
    <section role="region" aria-label="Plugins" className="min-h-0 flex-1">
      {session.device ? <RemotePluginSettings key={sessionId} api={api} readOnly={remoteReadOnly} onDirtyChange={setPluginDraftCount} />
        : <PluginsSettings api={api} onDirtyChange={setPluginDraftCount} />}
    </section>
  ) : selectedAppArea === "phonelink" ? (
    session.device
      ? <p className="text-muted-foreground px-4 py-4 text-sm sm:px-6">Open PhoneLink on {session.device} to manage phone access.</p>
      : open ? <PhoneLinkPanel api={api} onOpenNetwork={() => changeTab("network")} /> : null
  ) : selectedAppArea === "goals" ? (
    open ? <GoalsSettings api={api} sessionId={sessionId} profiles={targetProfiles} /> : null
  ) : selectedAppArea === "cron" ? (
    open ? <CronJobsPanel api={api} /> : null
  ) : (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      {panelBody()}
    </div>
  );
  // These two are about this computer, also while the settings are another computer's.
  const aboutHere = selectedAppArea === "sidebar" || (selectedAppArea === "voice" && hasVoice);
  const body = mode === "agent" ? agentContent : (
    <SettingsShell areas={appAreas} selected={selectedAppArea} onSelect={(next) => changeTab(next)} jump={settingsJump}
      page={selectedAppArea === "voice" && voice.runsOn ? { title: "Runs On", onBack: () => voiceSetup?.leaveComputers() } : null}
      title={<DialogTitle className="text-[15px] leading-none font-semibold">Settings</DialogTitle>}
      scope={scope}
      caption={session.device && !aboutHere ? <DialogDescription>On {session.device}</DialogDescription> : undefined}>
      <div role="tabpanel" aria-label={selectedAppAreaLabel} className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {deviceAccessMessage && !aboutHere
          ? <p role="status" className="text-muted-foreground px-4 pb-2 text-sm sm:px-6">{deviceAccessMessage}</p> : null}
        {appContent}
      </div>
    </SettingsShell>
  );

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      {isMobile ? (
        <SheetContent
          side="right"
          className="h-dvh w-full max-w-full gap-0 overflow-hidden p-0 pl-(--safe-left) sm:max-w-full"
        >
          {body}
        </SheetContent>
      ) : (
        <PanelDialogSurface>
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {body}
          </div>
        </PanelDialogSurface>
      )}
    </Dialog>
  );
}
