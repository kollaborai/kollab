import { createPortal } from "react-dom";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { lazy, Suspense, useEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { BookFilled, ArrowDownFilled, EyeFilled, EyeSlashFilled, CategoryFilled, MagicStarFilled, MessageQuestionFilled, AddFilled, Setting2Filled, PeopleFilled, UserAddFilled, SearchNormal1Filled, LifebuoyFilled, ShieldTickFilled } from "@aliimam/icons";
import type { EngineApi, AgentBundleEntry, AgentNetwork, ContactPeer, AgentPoolEntry, LiveAgent, ModelChoice, OfflineAgent, Profile, Session } from "@/api";
import { ModelPicker } from "@/components/shell/ModelPicker";
import { loadModelChoices, profileChoicesKey } from "@/components/shell/model-choices";
import { AgentPicker, choiceLabel } from "@/components/agents/AgentPicker";
import { Avatar, MascotAvatar } from "@/components/agents/Avatar";
import type { LaunchChoice } from "@/components/agents/launch-choices";
import { presenceActivity } from "@/components/gems/activity";
import type { Activity } from "@/components/gems/gem-face";
import { agentStatus, bundleName, roleDisplayName } from "@/components/panels/panel-model";
import { groupNetworkTree } from "@/components/shell/agent-network";
import { liveAgentOf } from "@/components/shell/live-agent";
import { KollabLogo } from "@/components/icons/kollab-logo";
import { APP_STORE_SUPPORT_URL } from "@/phonelink/version-gate";
import { agentMatches, dockRow, DockFolder, SidebarSettings, FoldedAgents, usePinShelf, type DockAgent } from "./AgentDock";
import { currentTask, placePin, providerKey, useDockActivity, useDockSettings, useDockTypes } from "./agent-dock";
import type { Room, RoomActivity } from "./agent-rooms";
import "./agent-dock.css";
import { useMascotHop } from "./mascot-hop";
import { pinRows, resizeRows } from "./pin-rows";
import { AgentSidebarList } from "@/components/shell/AgentSidebarRow";
import type { DockDrop } from "./pin-placement";
import type { SharedDock } from "./dock-sync";
import { resolveSidebarAgentType } from "./sidebar-agent-type";
import { DeviceSidebarList } from "@/components/shell/DeviceSidebarList";
import { relayDetachedTouches } from "@/components/shell/touch-relay";
import { sidebarAgentKey } from "@/components/shell/hidden-agents";
import {
  offlineWakeKey,
  offlineWakePresentation,
  type OfflineWakeRowState,
} from "@/components/shell/offline-wake";

import type { HiddenAgents } from "@/hooks/use-hidden-agents";
import type { SidebarOrder } from "@/hooks/use-sidebar-order";
import { HaltedLine } from "@/components/shell/HaltedLine";
import { buildLocalOrderRows, groupByFolder, newestFirst, orderedDevices, reorderDevicesWithinNetwork, reorderWithinFolder, orderKey, workspaceName, groupCount, isPluginGroup } from "@/components/shell/sidebar-order";
import { WorkspacePicker } from "@/components/shell/WorkspacePicker";
import { MENU_CARDS, MenuHoverCard, type MenuCard } from "@/components/shell/MenuHoverCard";
import { KNOCK_CARDS } from "@/components/shell/SessionKnocks";
import { HoverHelp } from "@/components/ui/hover-help";
import { lastRanLabel, since } from "@/last-ran";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Label } from "@/components/ui/label";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { agentName, formatSessionName, sessionHeading } from "@/utils/session-display";
import { cliHarness } from "@/utils/cli-harness";
import { inPhoneApp } from "@/utils/page-route";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar";

const RoomList = lazy(() =>
  import("./AgentRooms").then((module) => ({ default: module.RoomList })),
);
const NewRoom = lazy(() =>
  import("./AgentRooms").then((module) => ({ default: module.NewRoom })),
);

/**
 * kollab session sidebar, built from the same shadcn `Sidebar` primitives the
 * assistant-ui kit uses for its own `threadlist-sidebar`. The kit's `ThreadList`
 * is driven by assistant-ui's ThreadListRuntime, which kollab does not use --
 * sessions come from the engine's /sessions endpoint -- so the data layer is
 * ours while the design language stays the kit's.
 */
type LocalRow = { key: string; folder: string; session?: Session; offline?: OfflineAgent };

const FOLDED_KEY = "kollab.sidebar.folded";

/** A sidebar group its label folds away; the count stays in view while it is folded. */
function FoldGroup({
  label,
  count,
  previews,
  open,
  onOpenChange,
  children,
}: {
  label: ReactNode;
  count?: number;
  previews?: DockAgent[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  return (
    <Collapsible open={open} onOpenChange={onOpenChange} className="group/fold">
      <SidebarGroup className="gap-1 py-1.5">
        <SidebarGroupLabel
          asChild
          className="dock-heading hover:bg-sidebar-accent hover:text-sidebar-accent-foreground h-9 w-full cursor-pointer gap-2 px-2 text-xs transition-colors pointer-coarse:min-h-11"
        >
          <CollapsibleTrigger>
            <ArrowDownFilled className="size-3! motion-safe:transition-transform group-data-[state=closed]/fold:-rotate-90" />
            <span className="dock-group-name flex min-w-0 flex-1 items-center gap-x-1 overflow-hidden text-left whitespace-nowrap">{label}</span>
            {!open && previews && <FoldedAgents agents={previews} />}
            {count === undefined ? null : <span className="dock-count tabular-nums">{count}</span>}
          </CollapsibleTrigger>
        </SidebarGroupLabel>
        <CollapsibleContent>{children}</CollapsibleContent>
      </SidebarGroup>
    </Collapsible>
  );
}

const FOOTER_BUTTON =
  "size-[44px] min-w-[44px] p-2 text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground lg:size-7 lg:min-w-7 lg:p-1.5";

/** One footer icon with its hover card above it; the card's title is the button's name. */
function FooterButton({ card, className = "", off, ...props }: { card: MenuCard; off?: boolean } & ComponentProps<typeof Button>) {
  return (
    <MenuHoverCard card={card} side="top" off={off}>
      <Button type="button" variant="ghost" size="icon" aria-label={card.title} className={`active:scale-90 ${FOOTER_BUTTON} ${className}`} {...props} />
    </MenuHoverCard>
  );
}

const AVATAR_SIZE = 56;

export function AppSidebar({
  sessions,
  editingTypes = false,
  rooms = [],
  roomId,
  roomActivity,
  onRoom,
  onUpdateRoom,
  onForgetRoom,
  profiles,
  profilesLoaded,
  api,
  agents,
  liveAgents,
  launchChoices,
  network,
  offline,
  offlineWakeStates,
  hiddenAgents,
  sidebarOrder,
  sharedDock,
  bundles,
  selectedProfile,
  selectedIdentity,
  selectedBundle,
  workspacePath,
  activeId: selectedSessionId,
  activeActivity,
  opening,
  busy,
  creationError,
  selectedModel,
  selectedEffort,
  onModelPick,
  onIdentityChange,
  onAgentListOpen,
  onBundleChange,
  onWorkspaceChange,
  onApps,
  onAgents,
  onLaunchTeam,
  onSettings,
  sidebarSettingsHost,
  onHalt,
  onOpenKnocks,
  onLearn,
  learnActive,
  onWhatsNew,
  whatsNewActive,
  onManageProfiles,
  // Named `onSelectSession`, not `onSelect`: ComponentProps<typeof Sidebar>
  // already carries the DOM `onSelect` handler, and the collision widens the
  // callback argument to `string | SyntheticEvent`.
  onSelectSession,
  onSelectRemote,
  onStartOffline,
  onCreate,
  onDelete,
  onProperties,
  ...props
}: ComponentProps<typeof Sidebar> & {
  sessions: Session[];
  editingTypes?: boolean;
  rooms?: Room[];
  roomId?: string;
  roomActivity?: RoomActivity;
  onRoom?: (room: Room) => void;
  onUpdateRoom?: (room: Room) => void;
  onForgetRoom?: (id: string) => void;
  profiles: Profile[];
  profilesLoaded: boolean;
  /** For the workspace picker's folder lists. */
  api: EngineApi;
  agents: AgentPoolEntry[];
  /** Every running agent, one per process: a row finds its own by its instance, never by name. */
  liveAgents: LiveAgent[];
  /** What New Session can start in the chosen folder: its roster, then the other rosters (an agent running in another folder is free here). */
  launchChoices: LaunchChoice[];
  network: AgentNetwork;
  /** Agents that ran in this folder and are not running; a click starts one. */
  offline: OfflineAgent[];
  /** Per-identity/workspace opening and recovery state for local offline starts. */
  offlineWakeStates?: Record<string, OfflineWakeRowState>;
  /** The rows hidden for every window of this engine, and how to change that. */
  hiddenAgents: HiddenAgents;
  /** The saved order of this computer's agents, kept by the engine. */
  sidebarOrder: SidebarOrder;
  sharedDock?: SharedDock;
  bundles: AgentBundleEntry[];
  selectedProfile: string;
  selectedIdentity: string;
  selectedBundle: string;
  workspacePath: string;
  activeId: string | null;
  /** The open session's live action, read from its thread; other rows act out their presence's tool. */
  activeActivity?: Activity | null;
  /** The row being opened, and why it could not be. */
  opening?: { id: string; error?: string } | null;
  busy: boolean;
  creationError?: string | null;
  /** New Session's picked model and effort; empty is the profile's own. */
  selectedModel: string;
  selectedEffort: string;
  onModelPick: (choice: ModelChoice) => void;
  onIdentityChange: (identity: string) => void;
  /** A list of agents opens: New Session, its agent picker, or this whole sidebar on a phone. */
  onAgentListOpen?: () => void;
  onBundleChange: (bundle: string) => void;
  onWorkspaceChange: (path: string) => void;
  onApps: () => void;
  /** Opens the Agents view: every roster and team this folder can start. */
  onAgents: () => void;
  /** Opens the shared team launch sheet from New Session. */
  onLaunchTeam: () => void;
  onSettings: (tab?: "sidebar") => void;
  sidebarSettingsHost?: HTMLDivElement | null;
  /** Open Settings on the Halt and Resume screen (works with no chat open). */
  onHalt: () => void;
  /** Open the Knocks card in this folder, where a contact is allowed to message agents. */
  onOpenKnocks: (folder?: string) => void;
  onLearn: () => void;
  learnActive: boolean;
  onWhatsNew: () => void;
  whatsNewActive: boolean;
  onManageProfiles: () => void;
  /** Resolves true once the chat is open. */
  onSelectSession: (id: string) => Promise<boolean>;
  /** Opens an agent on another computer, first starting an agent here to carry the network if none is on it. */
  onSelectRemote: (handle: string) => Promise<boolean>;
  /** Starts an offline agent as itself; resolves true once its chat is open. */
  onStartOffline: (identity: string, workspace: string, conversationId?: string) => Promise<boolean>;
  onCreate: () => Promise<boolean>;
  onDelete: (id: string) => void;
  /** A session's Agent Settings: its row menu or a right-click (long press) for Session, a double-click on its gem for Appearance. */
  onProperties: (id: string, tab?: "chat") => void;
}) {
  const { setOpenMobile, openMobile, isMobile } = useSidebar();
  // Older checks draw the sidebar without a page.
  const phoneApp = typeof window !== "undefined" && inPhoneApp(window.location.pathname);
  const onOpenContact = (contact: ContactPeer) => {
    setOpenMobile(false);
    onOpenKnocks(contact.folder);
  };
  const { hidden: hiddenList, error: hiddenError, hide, show, showAll } = hiddenAgents;
  const hiddenKeys = useMemo(() => new Set(hiddenList.map((agent) => agent.key)), [hiddenList]);
  // Deleting a session stops its daemon and is irreversible, so it goes behind
  // an AlertDialog rather than the bare "x" the previous shell shipped.
  const [pendingDelete, setPendingDelete] = useState<Session | null>(null);
  const bundleOptions = useMemo(() => {
    const seen = new Set<string>();
    const options = bundles.filter((bundle) => {
      if (seen.has(bundle.name)) return false;
      seen.add(bundle.name);
      return true;
    });
    if (!seen.has("default")) options.unshift({ name: "default" });
    return options;
  }, [bundles]);
  const poolByName = useMemo(
    () => new Map(agents.map((agent) => [agent.name, agent])),
    [agents],
  );
  const [optionsOpen, setOptionsOpen] = useState(false);
  useEffect(() => {
    if (openMobile || optionsOpen) onAgentListOpen?.();
  }, [openMobile, optionsOpen, onAgentListOpen]);
  const [hiddenOpen, setHiddenOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  useEffect(() => {
    if (learnActive || whatsNewActive) setOptionsOpen(false);
  }, [learnActive, whatsNewActive]);
  // A lifted row's clone replaces the element a touch started on; keep that touch reaching the drag.
  useEffect(() => relayDetachedTouches(window), []);
  // The model picker's list is asked for as the shell loads, and again when the profiles change, so the Model
  // button opens on a list that is already complete (#953). The engine has been learning it since it started.
  const profilesKey = profileChoicesKey(profiles);
  useEffect(() => {
    if (!profilesLoaded) return;
    void loadModelChoices(api, { profiles, profilesLoaded });
  }, [api, profilesKey, profilesLoaded]);
  // Every live agent on this computer is a session row (the engine lists them); these are the other computers'.
  // The #158 tree: NETWORKS > DEVICES > WORKSPACES > AGENTS across every network
  // this device belongs to; an engine without the aggregate synthesizes one
  // group from the flat rows, so the sidebar never regresses.
  const networkTree = useMemo(
    () => groupNetworkTree(network.networks, network.device, network.remote),
    [network.networks, network.device, network.remote],
  );
  const visibleNetworks = networkTree.map((net) => ({
    ...net,
    devices: orderedDevices(net.id, net.devices.map((dev) => ({
      ...dev,
      workspaces: dev.workspaces.map((ws) => {
        const agents = ws.agents.filter((agent) => !hiddenKeys.has(sidebarAgentKey({
          name: agent.name, device: agent.device || dev.device,
          workspace: agent.workspace || ws.label, network: agent.network || net.id,
        })));
        const folder = JSON.stringify(["remote", net.id, dev.device, ws.label || ""]);
        const rows = agents.map((agent) => ({
          key: orderKey(
            agent.workspace || ws.label,
            agent.handle || `${agent.name}@${agent.device || dev.device}`,
            ["remote", net.id, dev.device],
          ),
          folder,
          agent,
        }));
        const orderRows = groupByFolder(rows, sidebarOrder.order);
        return {
          ...ws,
          agents: orderRows.flatMap((group) => group.rows.map((row) => row.agent)),
          orderRows,
        };
      }).filter((ws) => ws.agents.length),
    })).filter((dev) => dev.workspaces.length), sidebarOrder.order),
  }));
  // Groups the viewer folded away, remembered in this browser only.
  const [folded, setFolded] = useState<Record<string, boolean>>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(FOLDED_KEY) || "{}");
      return saved && typeof saved === "object" ? saved : {};
    } catch {
      return {};
    }
  });
  const fold = (key: string, open: boolean) =>
    setFolded((prev) => {
      const next = { ...prev, [key]: !open };
      try {
        localStorage.setItem(FOLDED_KEY, JSON.stringify(next));
      } catch {
        // Blocked storage (a private window): the fold lasts this visit.
      }
      return next;
    });
  // An agent opened on another computer is a session too; it stays in its computer's group.
  const localSessions = useMemo(() => sessions.filter((session) => !session.device), [sessions]);
  // A running agent is hidden as the process it is, not as its name in a folder.
  const instanceOf = (session: Session) => session.instance || session.session_id;
  const sessionKey = (session: Session) => sidebarAgentKey({ instance: instanceOf(session) });
  const offlineKey = (agent: OfflineAgent) => sidebarAgentKey({ name: agent.identity, workspace: agent.workspace });
  // An offline row wears the persona the engine found for it, else the live pool's entry of that name.
  const offlineLook = (agent: OfflineAgent) => (agent.avatar ? agent : poolByName.get(agent.identity));
  const offlineName = (agent: OfflineAgent) => agentName(agent.identity, offlineLook(agent)?.display_name);
  const remoteName = (name: string, displayName?: string | null) =>
    agentName(name, displayName?.trim() ? displayName : poolByName.get(name)?.display_name);
  const visibleSessions = localSessions.filter((session) => !hiddenKeys.has(sessionKey(session)));
  const visibleOffline = offline.filter((agent) => !hiddenKeys.has(offlineKey(agent)));
  // This computer's rows grouped by folder, in the order the engine saved.
  // Duplicate live sessions have distinct session/conversation keys; persona
  // anchors keep order stable when a session becomes offline or its id rotates.
  const dock = useDockSettings(sharedDock);
  const savedGroups = useMemo(
    () => groupByFolder<LocalRow>(buildLocalOrderRows(visibleSessions, visibleOffline, [...sidebarOrder.order, ...dock.pins]), sidebarOrder.order),
    [visibleSessions, visibleOffline, sidebarOrder.order, dock.pins],
  );
  // The phone app starts with the agent who did something last. The order is taken when the list opens and stays until it closes, so no row
  // moves under a finger. A list that is always open takes it again with the first news after the app came back.
  const taken = useRef<Map<string, string[]> | null>(null);
  const known = useRef(savedGroups);
  const before = useRef<typeof savedGroups | null>(null);
  known.current = savedGroups;
  useEffect(() => {
    const onVisibility = () => { if (!isMobile && document.visibilityState === "visible") before.current = known.current; };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [isMobile]);
  if ((isMobile && !openMobile) || (before.current && before.current !== savedGroups)) taken.current = before.current = null;
  if (phoneApp && !taken.current && (!isMobile || openMobile) && savedGroups.some((group) => group.rows.length)) {
    taken.current = new Map(newestFirst(savedGroups, (row) => row.session?.last_activity ?? row.offline?.last_activity)
      .map((group) => [group.folder, group.rows.map((row) => row.key)]));
  }
  const folderGroups = !taken.current ? savedGroups : savedGroups.map((group) => {
    const keys = taken.current!.get(group.folder) ?? [];
    keys.push(...group.rows.map((row) => row.key).filter((key) => !keys.includes(key))); // who came since then is at the end
    taken.current!.set(group.folder, keys);
    return { ...group, rows: [...group.rows].sort((a, b) => keys.indexOf(a.key) - keys.indexOf(b.key)) };
  });
  const pickedAgent = launchChoices.find((choice) => choice.ref === selectedIdentity);
  const identityLabel = pickedAgent ? choiceLabel(pickedAgent) : "Next Free Agent";
  const modelLabel =
    [
      selectedModel || profiles.find((profile) => profile.name === selectedProfile)?.model || selectedProfile,
      selectedEffort,
    ]
      .filter(Boolean)
      .join(" · ") || "default";
  // On a phone the sidebar is a sheet over the chat: close it when the chat changes.
  const create = async () => {
    if (await onCreate()) {
      setOptionsOpen(false);
      setOpenMobile(false);
    } else {
      setOptionsOpen(true);
    }
  };

  const [pair, setPair] = useState<string[] | null>(null);
  const [search, setSearch] = useState<string | null>(null);
  const findButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLDivElement>(null);
  const query = search?.trim().toLowerCase() || "";
  const metadata = useDockTypes(api, [...visibleSessions.map((session) => session.workspace || ""), ...visibleOffline.map((row) => row.workspace)],
    workspacePath.trim(), bundles, editingTypes);
  // A room unmounts the solo thread, but keeps its selection for the return trip.
  const activeId = roomId ? null : selectedSessionId;
  const activity = useDockActivity(sessions, liveAgents, activeId);
  const entries = new Map<string, DockAgent>();
  const close = () => setOpenMobile(false);

  for (const { rows } of folderGroups) for (const { key, session, offline: away } of rows) {
    if (session) {
      const id = session.session_id;
      const gem = session.identity || session.agent || "";
      const agent = liveAgentOf(session, liveAgents);
      const look = poolByName.get(session.identity || "");
      const live = Boolean(agent) || session.active !== false;
      const heading = sessionHeading(session, look?.display_name);
      const location = session.workspace || workspacePath;
      const note = opening?.id === id ? opening : null;
      const recent = activity.get(instanceOf(session));
      const action = roomId ? roomActivity?.get(id) : null;
      const task = currentTask(agent) || (action ? "Working" : recent?.last);
      const status = !live ? "Offline" : task || cliHarness(session)?.label || agentStatus(agent?.state || "idle");
      const idle = live && !action && (!agent || agent.state === "idle");
      const line = phoneApp && idle ? (session.last_activity != null ? `Idle · ${since(session.last_activity)}` : "Idle") : status;
      const details = metadata(resolveSidebarAgentType(look, session.agent), location);
      entries.set(key, {
        key, name: heading, location, ...details, provider: providerKey(session, profiles), model: session.model,
        activity: [agent?.solo ? "Off Hub" : "", line].filter(Boolean).join(" · "),
        title: [heading, formatSessionName(session.name, id), session.harness, location, task].filter(Boolean).join(" · "),
        member: live && !session.halted ? { id, name: heading, gem, location, instance: session.instance } : undefined,
        waiting: session.acp_waiting, unread: recent?.unread, active: id === activeId,
        error: note?.error, opening: Boolean(note && !note.error),
        open: () => onSelectSession(id),
        hide: () => hide({ key: sessionKey(session), label: heading, detail: location, instance: instanceOf(session) }),
        properties: session.identity ? (tab) => { close(); onProperties(id, tab); } : undefined,
        remove: session.external ? undefined : () => setPendingDelete(session),
        avatar: <MascotAvatar spot="sidebar" maxScale={2} size={AVATAR_SIZE}
          gem={gem} avatar={look?.avatar} displayName={look?.display_name} folder={session.workspace}
          where={session.workspace} caste={look?.caste} color={look?.color} state={agent ? agent.state : live ? "idle" : "offline"}
          live={live} animationPriority={live && id === activeId ? "active" : "still"}
          activity={id === activeId ? activeActivity : action ?? presenceActivity(agent?.current_tool)} season="auto" follow />,
      });
    } else if (away) {
      const look = offlineLook(away);
      const name = offlineName(away);
      const wakeState = offlineWakeStates?.[offlineWakeKey(away)];
      const wake = offlineWakePresentation(wakeState);
      const wakeTitle = wakeState?.phase === "uncertain"
        ? `Check ${name} status in ${away.workspace}`
        : wakeState?.phase === "error"
          ? `Retry ${name} in ${away.workspace}`
          : `Start ${name} in ${away.workspace}`;

      entries.set(key, {
        key, name, location: away.workspace, ...metadata(resolveSidebarAgentType(poolByName.get(away.identity)), away.workspace),
        activity: `Offline · ${lastRanLabel(away.last_ran)}`,
        disabled: busy || wake.opening, testId: `offline-${away.identity}`, title: wakeTitle,
        opening: wake.opening, error: wake.error,
        open: () => onStartOffline(away.identity, away.workspace, away.conversation_id),
        hide: () => hide({ key: offlineKey(away), label: name, detail: away.workspace }),
        avatar: <MascotAvatar spot="sidebar" maxScale={2} size={AVATAR_SIZE}
          gem={away.identity} avatar={look?.avatar} displayName={look?.display_name} folder={away.workspace}
          where={away.workspace} caste={look?.caste} color={look?.color} state="offline" live={false} season="auto" follow />,
      });
    }
  }
  const remoteSessions = new Map(sessions.filter((session) => session.device).map((session) => [session.session_id, session]));
  for (const net of visibleNetworks) for (const dev of net.devices) for (const ws of dev.workspaces) {
    for (const group of ws.orderRows) for (const { key, agent } of group.rows) {
      const id = agent.handle || "";
      const note = id && opening?.id === id ? opening : null;
      const connected = remoteSessions.get(id);
      const session = connected?.device === agent.device ? connected : undefined;
      const action = roomId ? roomActivity?.get(id) : null;
      const up = net.live !== false && network.live !== false && agent.state !== "offline";
      const seen = agent.last_seen ? `Seen ${since(agent.last_seen)}` : "";
      const name = remoteName(agent.name, agent.display_name);
      const location = [agent.device || dev.device, ws.label, net.name].filter(Boolean).join(" · ");
      const look = poolByName.get(agent.name);
      entries.set(key, {
        key, name, location, title: `Open ${name} on ${agent.device}`,
        // The remote computer owns the role. A local name match cannot override it.
        type: agent.agent_type, role: agent.display_name, provider: providerKey(session ?? { harness: agent.harness }, []),
        model: session?.model, unread: session && activity.get(instanceOf(session))?.unread,
        activity: agent.state === "offline" ? ["Offline", seen].filter(Boolean).join(" · ")
          : !up ? seen || "Not Connected" : agent.current_tool?.name || (action ? "Working" : agentStatus(agent.state)),
        active: Boolean(id) && id === activeId, disabled: !id, waiting: up && agent.acp_waiting,
        opening: Boolean(note && !note.error), error: note?.error,
        member: id && up ? { id, name, gem: agent.name, location, device: agent.device, network: net.id } : undefined,
        open: () => onSelectRemote(id),
        hide: () => hide({
          key: sidebarAgentKey({ name: agent.name, device: agent.device || dev.device, workspace: agent.workspace || ws.label, network: agent.network || net.id }),
          label: name, detail: location,
        }),
        avatar: <MascotAvatar spot="sidebar" maxScale={2} size={AVATAR_SIZE}
          gem={agent.name} avatar={look?.avatar} displayName={look?.display_name} where={agent.device}
          caste={look?.caste} color={look?.color} state={up ? agent.state || "idle" : "offline"} live={up}
          animationPriority={up && Boolean(id) && id === activeId ? "active" : "still"}
          activity={id && id === activeId ? activeActivity : up ? action ?? presenceActivity(agent.current_tool) : null} season="auto" follow />,
      });
    }
  }
  const pinKeys = new Set(dock.pins);
  const inFolder = (agent: DockAgent) => !pinKeys.has(agent.key);
  const folderAgents = (rows: { key: string }[]) => rows.map((row) => entries.get(row.key)!).filter(inFolder);
  const deviceAgents = (device: typeof visibleNetworks[number]["devices"][number]) =>
    device.workspaces.flatMap((ws) => ws.orderRows.flatMap((group) => folderAgents(group.rows)));
  const rows = pinRows(dock.pins, dock.layout);
  const visibleRows = rows.map((row) => row.filter((key) => entries.has(key)));
  const pinned = visibleRows.flatMap((row) => row.map((key) => entries.get(key)!));
  const pinWidths = visibleRows.flatMap((row) => row.map(() => row.length));
  const shelf = usePinShelf(pinned, dock.layout, dock.options.motion, !query && !folded.pins);
  const setPin = (key: string, index: number | null) => {
    const pins = index === null ? dock.pins.filter((pin) => pin !== key) : placePin(dock.pins, key, index);
    shelf.reveal.current = index !== null && pins.indexOf(key) !== dock.pins.indexOf(key) ? { key, previewed: false } : null;
    dock.savePins(pins, resizeRows(dock.pins, sharedDock?.rows ?? dock.layout, key, index));
    if (index !== null) { fold("pins", true); setSearch(null); }
  };
  const drop = (key: string, target: DockDrop) => {
    if (target.kind === "room") {
      if (target.key && key !== target.key) setPair([key, target.key]);
    } else if (target.rows) {
      shelf.reveal.current = { key, previewed: true };
      const pins = target.rows.flat();
      const preset = pinRows(pins, dock.layout);
      // Sorting within a row should not silently switch off a chosen preset.
      const sameShape = target.rows.length === preset.length &&
        target.rows.every((row, i) => row.length === preset[i].length);
      if (sameShape && !Array.isArray(dock.layout)) {
        dock.savePins(pins, resizeRows(dock.pins, sharedDock?.rows ?? dock.layout, key, pins.indexOf(key)));
      } else {
        dock.savePins(pins, target.rows.map((row) => row.length), true);
      }
    } else {
      setPin(key, 0);
    }
  };
  const { prepare, cancel: cancelHop, overlay } = useMascotHop();
  const actions = {
    prepare, options: dock.options, pins: dock.pins, busy, primary: pinned[0]?.key,
    newRoom: (key: string) => setPair([key]), settings: () => { close(); onSettings("sidebar"); }, setPin, close,
  };
  const matches = query ? [...entries.values()].filter((agent) => agentMatches(agent, query)) : [];
  const openRoom = (room: Room) => { cancelHop(); setPair(null); onRoom?.(room); close(); };
  const toggle = (key: string) => () => fold(key, Boolean(folded[key]));

  return (
    <>
      {overlay}
      {/* Use the live roster and its one preference store, even with the phone drawer closed. */}
      {sidebarSettingsHost && createPortal(
        <SidebarSettings dock={dock} preview={pinned[0] || entries.values().next().value} />,
        sidebarSettingsHost,
      )}
      <Sidebar variant="floating" {...props}>
      <div aria-hidden="true" className="tri-lattice" />
      <SidebarHeader className="h-[var(--shell-header-height,3rem)] shrink-0 justify-center py-0">
        <div className="flex h-8 shrink-0 items-center gap-0.5 px-2">
          <KollabLogo glass className="h-6 w-auto shrink-0" />
          <span className="sr-only">kollab</span>
          <Button ref={findButton} type="button" variant="ghost" size="icon" aria-label="Find Agent" title="Find Agent" aria-pressed={search !== null}
            className="text-muted-foreground hover:text-foreground aria-pressed:text-highlight ml-auto size-8 shrink-0 pointer-coarse:size-11"
            onClick={() => setSearch(search === null ? "" : null)}><SearchNormal1Filled className="size-[1.075rem]" /></Button>
          <Popover open={optionsOpen} onOpenChange={setOptionsOpen}>
            <MenuHoverCard card={MENU_CARDS.sessionOptions} side="bottom" off={optionsOpen} status={`Starts ${identityLabel} on ${modelLabel}.`}>
              <PopoverTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={busy}
                  aria-label={MENU_CARDS.sessionOptions.title}
                  data-testid="new-session-options"
                  className="text-muted-foreground hover:text-foreground size-8 shrink-0 pointer-coarse:size-11"
                >
                  {busy ? <MetaballLoader size={16} aria-hidden="true" /> : <UserAddFilled className="size-4" />}
                </Button>
              </PopoverTrigger>
            </MenuHoverCard>
            <PopoverContent
              side="bottom"
              align="start"
              collisionPadding={16}
              className="w-80 p-0"
            >
              <div className="bg-foreground/[0.04] flex items-center gap-3 px-4 py-3">
                <Avatar
                  gem={pickedAgent?.name ?? ""}
                  avatar={pickedAgent?.avatar}
                  displayName={pickedAgent?.display_name}
                  folder={workspacePath.trim()}
                  caste={pickedAgent?.caste}
                  color={pickedAgent?.color}
                  state="idle"
                  live
                  season="auto"
                  follow
                  size={40}
                />
                <div className="min-w-0">
                  <p className="text-sm font-medium">New Session</p>
                  <p className="text-muted-foreground truncate text-xs">
                    {identityLabel} · {modelLabel}
                  </p>
                </div>
              </div>
              <div className="grid grid-cols-[4.75rem_minmax(0,1fr)] items-center gap-x-3 gap-y-2.5 px-4 py-3">
                <Label htmlFor="new-session-gem" className="text-muted-foreground text-xs font-normal">
                  Agent
                </Label>
                <AgentPicker
                  id="new-session-gem"
                  choices={launchChoices}
                  value={selectedIdentity}
                  onChange={onIdentityChange}
                  onOpen={onAgentListOpen}
                  folder={workspacePath.trim()}
                />
                <Label htmlFor="new-session-agent" className="text-muted-foreground text-xs font-normal">
                  Type
                </Label>
                <Select value={selectedBundle || "default"} onValueChange={onBundleChange}>
                  <SelectTrigger id="new-session-agent" size="sm" className="w-full">
                    <SelectValue placeholder={bundleName()} />
                  </SelectTrigger>
                  <SelectContent>
                    {bundleOptions.map((bundle) => (
                      <SelectItem key={bundle.name} value={bundle.name}>
                        {/* No profile suffix: a web session always sends the Model
                            field's profile, so the bundle's preferred one never
                            applies ("coder · default" also read as two agents). */}
                        {roleDisplayName(bundle.name, bundle.display_name)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Label htmlFor="new-session-model" className="text-muted-foreground text-xs font-normal">
                  Model
                </Label>
                <ModelPicker
                  id="new-session-model"
                  api={api}
                  profiles={profiles}
                  value={{ profile: selectedProfile, model: selectedModel, effort: selectedEffort }}
                  onPick={onModelPick}
                  disabled={!profiles.length}
                  folder={workspacePath.trim()}
                />
                <Label htmlFor="new-session-workspace" className="text-muted-foreground text-xs font-normal">
                  Workspace
                </Label>
                <WorkspacePicker api={api} value={workspacePath} onChange={onWorkspaceChange} />
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mx-4 mb-3 w-[calc(100%-2rem)] justify-start"
                onClick={() => {
                  setOptionsOpen(false);
                  onLaunchTeam();
                }}
              >
                <PeopleFilled className="size-4" />
                Launch a Team
              </Button>
              {creationError ? (
                <div role="alert" className="text-destructive bg-destructive/10 px-4 py-3 text-xs leading-relaxed break-words whitespace-pre-wrap">
                  {creationError}
                </div>
              ) : null}
              <div className="bg-foreground/[0.04] flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
                <HoverHelp side="bottom" align="start" text="Opens your saved profiles. A profile picks the provider, model and endpoint a new session talks to.">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setOptionsOpen(false);
                      // Let the Popover restore focus before the Dialog takes focus.
                      requestAnimationFrame(() => onManageProfiles());
                    }}
                  >
                    Manage Profiles
                  </Button>
                </HoverHelp>
                <Button type="button" size="sm" disabled={busy} onClick={create}>
                  <AddFilled className="size-4" />
                  Start Session
                </Button>
              </div>
            </PopoverContent>
          </Popover>
          <MenuHoverCard card={MENU_CARDS.agents} side="bottom">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => {
                setOpenMobile(false);
                onAgents();
              }}
              aria-label={MENU_CARDS.agents.title}
              className="text-muted-foreground hover:text-foreground size-8 shrink-0 pointer-coarse:size-11"
            >
              <PeopleFilled className="size-4" />
            </Button>
          </MenuHoverCard>
        </div>
      </SidebarHeader>
      {search !== null && <div className="dock-search bg-muted/60 focus-within:bg-muted mx-3 mb-2 flex shrink-0 items-center rounded-lg px-3">
        <input ref={searchInput} autoFocus type="search" aria-label="Find Agent" placeholder="Name, type or folder" value={search}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) return;
            if (event.key === "Escape") {
              event.stopPropagation();
              setSearch(null);
              findButton.current?.focus();
            } else if (query && event.key === "ArrowDown") {
              event.preventDefault();
              results.current?.querySelector<HTMLButtonElement>("[data-dock-key]:enabled")?.focus();
            }
          }}
          onChange={(event) => setSearch(event.target.value)}
          className="min-w-0 flex-1 bg-transparent py-2 text-sm outline-none pointer-coarse:min-h-11" />
        {query && <span role="status" className="text-muted-foreground pl-2 text-xs tabular-nums">
          {matches.length}<span className="sr-only">{matches.length === 1 ? " match" : " matches"}</span>
        </span>}
      </div>}
      {!query && pinned.length > 0 && <section ref={shelf.ref} data-pin-shelf data-dock-motion={dock.options.motion} className="dock-shelf">
        <DockFolder title="Pinned" name="Pinned" count={pinned.length} previews={pinned}
          collapsed={!!folded.pins} onToggle={toggle("pins")}>
          <AgentSidebarList id="pinned" beginDrag={sidebarOrder.beginDrag} shelf onDockDrop={drop} pinRows={rows}
            onReorder={(key, index) => setPin(key.slice(4), dock.pins.indexOf(pinned[index].key))}>
            {pinned.map((agent, index) => dockRow(agent, index, true, actions, undefined, pinWidths[index]))}
          </AgentSidebarList>
        </DockFolder>
      </section>}
      <SidebarContent className="dock-scroll gap-1" data-dock-motion={dock.options.motion}>
        {query ? <SidebarGroup ref={results} onKeyDown={(event) => {
          // Move real focus so the same card and Enter action work in every list.
          if (event.defaultPrevented || event.nativeEvent.isComposing || !(event.target instanceof HTMLButtonElement)
            || !event.target.hasAttribute("data-dock-key")) return;
          if (!["ArrowDown", "ArrowUp", "Escape"].includes(event.key)) return;
          event.preventDefault();
          event.stopPropagation();
          const rows = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("[data-dock-key]:enabled"));
          const index = rows.indexOf(event.target);
          if (event.key === "Escape" || (index === 0 && event.key === "ArrowUp")) searchInput.current?.focus();
          else rows[index + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
        }}>
          <AgentSidebarList id="search" beginDrag={sidebarOrder.beginDrag} onDockDrop={drop} pinRows={rows} onReorder={() => {}}>
            {matches.map((agent, index) => dockRow(agent, index, false, actions, agent.location))}
          </AgentSidebarList>
          {!matches.length && <p role="status" className="text-muted-foreground px-2 text-sm">No matching agents.</p>}
        </SidebarGroup> : <>
        {rooms.length > 0 && onUpdateRoom && onForgetRoom ? (
          <Suspense fallback={null}>
            <RoomList rooms={rooms} entries={entries} activeId={roomId} open={openRoom}
              onUpdate={onUpdateRoom} onForget={onForgetRoom} />
          </Suspense>
        ) : null}
        <FoldGroup
          label={
            <>
              <span className="shrink-0">This Computer</span>
              {network.device ? (
                <span className="dock-device-label text-muted-foreground min-w-0 truncate font-normal" title={network.device}>
                  {network.device}
                </span>
              ) : null}
            </>
          }
          count={visibleSessions.length + visibleOffline.length}
          previews={folded.local ? folderGroups.flatMap((group) => folderAgents(group.rows)) : undefined}
          open={!folded.local}
          onOpenChange={(open) => fold("local", open)}
        >
          <SidebarGroupContent>
              {/* No folder picked yet: ask about the first listed folder (a halt holds the whole network). */}
              <HaltedLine api={api} folder={workspacePath.trim() || folderGroups.find((group) => !isPluginGroup(group.folder))?.folder || ""} onOpen={onHalt} />
              {folderGroups.map((group) => {
                const id = JSON.stringify(["local", group.folder]);
                const members = folderAgents(group.rows);
                const moveRow = (key: string, to: number) => {
                  const target = group.rows.findIndex((row) => row.key === members[to]?.key);
                  const next = reorderWithinFolder(folderGroups, key, target, sidebarOrder.order);
                  if (next) void sidebarOrder.save(next);
                };
                return <DockFolder key={id} title={group.folder} name={workspaceName(group.folder)}
                  count={groupCount(group.folder, group.rows.length)} previews={members}
                  collapsed={!!folded[id]} onToggle={toggle(id)} folderCount={members.length}>
                  <AgentSidebarList id={id} beginDrag={sidebarOrder.beginDrag} onReorder={moveRow} onDockDrop={drop} pinRows={rows}>
                    {members.map((agent, index) => dockRow(agent, index, false, actions, undefined, undefined, phoneApp))}
                  </AgentSidebarList>
                </DockFolder>;
              })}
              {!visibleSessions.length && !visibleOffline.length ? (
                <p className="text-muted-foreground px-2 py-1 text-xs">
                  {localSessions.length || offline.length ? "No visible agents." : "No sessions yet."}
                </p>
              ) : null}
          </SidebarGroupContent>
        </FoldGroup>
        {visibleNetworks.map((net) => (
          <FoldGroup
            key={net.id}
            label={
              <>
                <span className="min-w-0 truncate">{net.name || "Network"}</span>
                {net.name && net.trust && <span className="text-muted-foreground shrink-0 text-xs font-normal">{net.trust}</span>}
              </>
            }
            count={net.devices.reduce((sum, dev) => sum + dev.workspaces.reduce((n, ws) => n + ws.agents.length, 0), 0)}
            previews={folded[`net:${net.id}`] ? net.devices.flatMap(deviceAgents) : undefined}
            open={!folded[`net:${net.id}`]}
            onOpenChange={(open) => fold(`net:${net.id}`, open)}
          >
            <SidebarGroupContent>
              {/* Full-width rows under small headers: nested sub-menus indented both sides and left the names a few letters wide. */}
              <DeviceSidebarList
                networkId={net.id}
                devices={net.devices}
                folded={folded} toggle={toggle}
                preview={(device) => <FoldedAgents agents={deviceAgents(device)} />}
                count={(dev) => dev.workspaces.reduce((sum, ws) => sum + ws.agents.length, 0)}
                beginDrag={sidebarOrder.beginDrag}
                onReorder={(key, to, devices) => {
                  const next = reorderDevicesWithinNetwork(net.id, devices, key, to, sidebarOrder.order);
                  if (next) void sidebarOrder.save(next);
                }}
              >
                {(dev) => dev.workspaces.map((ws) => {
                  const id = JSON.stringify(["remote", net.id, dev.device, ws.label]);
                  const members = ws.orderRows.flatMap((group) => folderAgents(group.rows));
                  return <DockFolder key={id} title={ws.label} name={ws.label || "Workspace"} count={ws.agents.length}
                    previews={members} collapsed={!!folded[id]} onToggle={toggle(id)} folderCount={members.length}>
                    <AgentSidebarList id={id} beginDrag={sidebarOrder.beginDrag} onDockDrop={drop} pinRows={rows}
                      onReorder={(key, to) => {
                        const target = ws.orderRows.flatMap((group) => group.rows).findIndex((row) => row.key === members[to]?.key);
                        const next = reorderWithinFolder(ws.orderRows, key, target, sidebarOrder.order);
                        if (next) void sidebarOrder.save(next);
                      }}>
                      {members.map((agent, index) => dockRow(agent, index, false, actions, undefined, undefined, phoneApp))}
                    </AgentSidebarList>
                  </DockFolder>;
                })}
              </DeviceSidebarList>
            </SidebarGroupContent>
          </FoldGroup>
        ))}
        {(network.contacts?.length ?? 0) > 0 ? (
          <FoldGroup
            label="Contacts"
            count={network.contacts?.length}
            open={!folded.contacts}
            onOpenChange={(open) => fold("contacts", open)}
          >
            <SidebarGroupContent>
              <SidebarMenu>
                {network.contacts?.map((contact) => (
                  <SidebarMenuItem key={contact.key}>
                    <MenuHoverCard card={KNOCK_CARDS.contact} side="right">
                      <SidebarMenuButton
                        className="dock-button pointer-coarse:min-h-11 text-muted-foreground"
                        onClick={() => onOpenContact(contact)}
                      >
                        <span className="dock-portrait">
                          <MascotAvatar
                            spot="sidebar"
                            maxScale={2}
                            gem={contact.key}
                            where={contact.device || ""}
                            state="offline"
                            live={false}
                            season="auto"
                            follow
                            size={AVATAR_SIZE}
                          />
                        </span>
                        <span className="dock-copy">
                          <span className="dock-identity"><span className="dock-name">{contact.label}</span></span>
                          <span className="dock-summary">Choose Agents</span>
                        </span>
                      </SidebarMenuButton>
                    </MenuHoverCard>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </FoldGroup>
        ) : null}
        </>}
      </SidebarContent>
      {pair ? <Suspense fallback={null}>
        <NewRoom entries={entries} pair={pair} onClose={() => setPair(null)} onCreate={openRoom} />
      </Suspense> : null}

      <SidebarFooter className="@container p-2 md:px-1.5">
        {sharedDock?.error && <p role="alert" className="text-destructive px-2 pb-1 text-xs break-words">{sharedDock.error}</p>}
        {hiddenError && !hiddenOpen ? (
          <p role="alert" className="text-destructive px-2 pb-1 text-xs break-words">{hiddenError}</p>
        ) : null}
        {sidebarOrder.warning ? (
          <p role="alert" className="text-destructive px-2 pb-1 text-xs break-words">
            Sidebar order needs recovery: {sidebarOrder.warning}
          </p>
        ) : null}
        {sidebarOrder.error ? (
          <p role="alert" className="text-destructive px-2 pb-1 text-xs break-words">
            Could not save sidebar order: {sidebarOrder.error}
          </p>
        ) : null}
        {/* One row of four: touch-size buttons in a grid, or a compact desktop row when it fits. */}
        <div
          data-sidebar="footer-actions"
          className="grid grid-cols-4 items-center justify-items-center max-lg:gap-x-1 gap-y-1 [&>button]:col-span-1 lg:@min-[14rem]:flex lg:@min-[14rem]:justify-between"
        >
          <Popover open={hiddenOpen} onOpenChange={setHiddenOpen}>
            <MenuHoverCard card={MENU_CARDS.hiddenAgents} side="top" off={hiddenOpen}>
              <PopoverTrigger asChild>
                <Button type="button" variant="ghost" size="icon" data-sidebar-hide-target aria-label={hiddenList.length ? `Hidden Agents (${hiddenList.length})` : "Hidden Agents"} className={`active:scale-90 ${FOOTER_BUTTON} w-auto gap-1 px-2 md:px-1`}>
                  <EyeSlashFilled className="size-4" />
                  {hiddenList.length ? <span className="text-xs tabular-nums" aria-hidden>{hiddenList.length}</span> : null}
                </Button>
              </PopoverTrigger>
            </MenuHoverCard>
            <PopoverContent side="top" align="start" className="w-72 max-w-[calc(100vw-2rem)] p-3">
              <p className="text-sm font-semibold">Hidden Agents</p>
              <p className="text-muted-foreground mt-1 text-xs">Hidden in every window and browser.</p>
              {hiddenError && <p role="alert" className="text-destructive mt-2 text-xs break-words">{hiddenError}</p>}
              {!hiddenList.length ? <p className="text-muted-foreground mt-2 text-xs">No hidden agents.</p> : null}
              <ul className="my-2 max-h-64 overflow-y-auto">
                {hiddenList.map((agent) => (
                  <li key={agent.key} className="flex items-center gap-2 py-1.5">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm">{agent.label}</p>
                      <p className="text-muted-foreground truncate text-xs" title={agent.detail}>{agent.detail}</p>
                    </div>
                    <Button size="sm" variant="ghost" aria-label={`Show ${agent.label}`} onClick={() => show(agent.key)}><EyeFilled className="size-4" />Show</Button>
                  </li>
                ))}
              </ul>
              {hiddenList.length ? <Button size="sm" variant="outline" className="w-full" onClick={showAll}>Show All</Button> : null}
            </PopoverContent>
          </Popover>
          <FooterButton
            card={MENU_CARDS.apps}
            onClick={() => {
              setOpenMobile(false);
              onApps();
            }}
            disabled={!selectedSessionId}
          >
            <CategoryFilled className="size-4" />
          </FooterButton>
          {/* Not modal: a modal menu kept a layer up through the page change and ate the next click. */}
          <DropdownMenu modal={false} open={helpOpen} onOpenChange={setHelpOpen}>
            <MenuHoverCard card={MENU_CARDS.help} side="top" off={helpOpen}>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={MENU_CARDS.help.title}
                  aria-current={learnActive || whatsNewActive ? "page" : undefined}
                  className={`active:scale-90 ${FOOTER_BUTTON} ${learnActive || whatsNewActive ? "bg-sidebar-accent text-sidebar-accent-foreground" : ""}`}
                >
                  <MessageQuestionFilled className="size-4" />
                </Button>
              </DropdownMenuTrigger>
            </MenuHoverCard>
            <DropdownMenuContent side="top" align="start" className="w-44">
              <DropdownMenuItem
                aria-current={learnActive ? "page" : undefined}
                onSelect={() => {
                  setOpenMobile(false);
                  onLearn();
                }}
              >
                <BookFilled />Learn
              </DropdownMenuItem>
              <DropdownMenuItem
                aria-current={whatsNewActive ? "page" : undefined}
                onSelect={() => {
                  setOpenMobile(false);
                  onWhatsNew();
                }}
              >
                <MagicStarFilled />What’s New
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <a href={APP_STORE_SUPPORT_URL} target="_blank" rel="noreferrer"><LifebuoyFilled />Support</a>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <a href="https://kollabor.ai/privacy" target="_blank" rel="noreferrer"><ShieldTickFilled />Privacy Policy</a>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <FooterButton
            card={MENU_CARDS.settings}
            onClick={() => {
              setOpenMobile(false);
              onSettings();
            }}
          >
            <Setting2Filled className="size-4" />
          </FooterButton>
        </div>
      </SidebarFooter>
      <SidebarRail className="dock-rail" />

      <AlertDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete This Session?</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingDelete ? sessionHeading(pendingDelete, poolByName.get(pendingDelete.identity || "")?.display_name) : "This session"}{" "}
              will be stopped and its conversation removed. This cannot be
              undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                // Read the id before clearing state; the dialog unmounts its
                // content on close and `pendingDelete` is null by the time an
                // async handler would otherwise read it.
                const id = pendingDelete?.session_id;
                setPendingDelete(null);
                if (id) onDelete(id);
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      </Sidebar>
    </>
  );
}
