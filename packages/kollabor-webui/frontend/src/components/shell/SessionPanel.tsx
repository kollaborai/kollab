import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import {
  InfoCircleFilled,
  CodeFilled,
  Hierarchy2Filled,
  ElectricityFilled,
  MessageTextFilled,
  SidebarRightFilled,
  Edit2Filled,
  MessageAddFilled,
  AddFilled,
  RefreshFilled,
  Setting2Filled,
  ShieldTickFilled,
  ShieldSlashFilled,
  TickCircleFilled,
  CpuFilled,
  GalleryFilled,
  Code1Filled,
  TrashFilled,
  Routing2Filled,
} from "@aliimam/icons";
import type {
  AgentPoolEntry,
  EngineApi,
  McpServerConfig,
  ModelChoice,
  Profile,
  Session,
  SessionMcp,
} from "@/api";
import { errorText } from "@/api";
import { useMcpAuthorization } from "@/components/panels/useMcpAuthorization";
import { mcpSettingsError } from "@/components/panels/mcpSettingsErrors";
import { applyModelChoice, PickError } from "@/components/shell/model-choice";
import { ModelPicker } from "@/components/shell/ModelPicker";
import { MENU_CARDS, MENU_COLORS, MenuHoverCard, type MenuCard } from "@/components/shell/MenuHoverCard";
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
import { Button } from "@/components/ui/button";
import { HoverHelp } from "@/components/ui/hover-help";
import { Input } from "@/components/ui/input";
import { TooltipProvider } from "@/components/ui/tooltip";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { CliBadge } from "@/components/shell/CliBadge";
import { TodoCard } from "@/components/shell/TodoCard";
import { SessionContextMeter } from "@/components/shell/SessionContextMeter";
import { SessionKnocks } from "@/components/shell/SessionKnocks";
import { KNOCKS_OPEN_EVENT, knocksOpenPending } from "@/knocks-card";
import { SIDEBAR_BREAKPOINT, useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { cliHarness } from "@/utils/cli-harness";
import { Separator } from "@/components/ui/separator";
import {
  APPROVAL_MODE_OPTIONS,
  formatApprovalMode,
  normalizeApprovalMode,
} from "@/utils/approval-mode";
import { formatSessionName, sessionHeading } from "@/utils/session-display";
import { usePlugins, type PluginViewKey } from "@/plugins/registry";
import { PluginMenuRows, pluginViews } from "@/plugins/surfaces";

export type SessionView =
  | "chat"
  | "trajectory"
  | "code"
  | "git"
  | "terminal"
  | "gallery"
  // A plugin's main-area tab (`k.view`, docs/specs/plugins.md): `plugin:<plugin id>:<view id>`.
  | PluginViewKey;

const VIEWS = [
  ["chat", "Chat", MessageTextFilled],
  ["trajectory", "Trajectory", Routing2Filled],
  ["code", "Code Editor", CodeFilled],
  ["git", "Git", Hierarchy2Filled],
  ["terminal", "Terminal", Code1Filled],
  ["gallery", "Gallery", GalleryFilled],
] as const;

// Ctrl+` (App.tsx) is the only view shortcut currently bound on main.
const VIEW_SHORTCUTS: Partial<Record<string, string>> = { terminal: "⌃`" };

function viewCard(id: string, label: string, Icon: ComponentType<{ className?: string }>): MenuCard {
  if (id in MENU_CARDS) return MENU_CARDS[id as keyof typeof MENU_CARDS];
  const plugin = id.split(":")[1] ?? "";
  return { title: label, description: `A view added by the ${plugin} plugin.`, icon: Icon, color: MENU_COLORS.tool };
}

// Code Editor, Git and Terminal work in the chat's folder, so a chat with no folder has none of them.
const FOLDER_VIEWS: readonly SessionView[] = ["code", "git", "terminal"];

type ViewTab = readonly [SessionView, string, ComponentType<{ className?: string }>];

// Whether the docked panel is open, per browser. Open unless closed here before.
const PANEL_KEY = "kollab.session-panel";

function storedOpen(): boolean {
  try {
    return window.localStorage.getItem(PANEL_KEY) !== "closed";
  } catch {
    return true;
  }
}

/** Pointer distance from the rail edge that starts a peek. */
const RAIL_PEEK_DISTANCE = 32;

/** Collapsed rail that temporarily reveals the full controls without changing the chat column width. */
export function FoldedRail({ rail, panel }: { rail: ReactNode; panel: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  const railRef = useRef<HTMLDivElement>(null);
  const [peek, setPeek] = useState(false);
  const peeking = useRef(false);
  peeking.current = peek;
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    if (peek) {
      setMounted(true);
      return;
    }
    const fold = window.setTimeout(() => setMounted(false), 300);
    return () => window.clearTimeout(fold);
  }, [peek]);

  const [railHeight, setRailHeight] = useState(0);
  const [panelHeight, setPanelHeight] = useState(0);
  const observer = useRef<ResizeObserver | null>(null);
  useLayoutEffect(() => {
    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const height = (entry.target as HTMLElement).scrollHeight;
        if (entry.target === railRef.current) setRailHeight(height);
        else setPanelHeight(height);
      }
    });
    observer.current = resizeObserver;
    if (railRef.current) {
      resizeObserver.observe(railRef.current);
      setRailHeight(railRef.current.scrollHeight);
    }
    return () => resizeObserver.disconnect();
  }, []);
  const panelRef = useCallback((node: HTMLDivElement | null) => {
    if (!node) return;
    observer.current?.observe(node);
    setPanelHeight(node.scrollHeight);
  }, []);

  useEffect(() => {
    let timer = 0;
    const onMove = (event: PointerEvent) => {
      if (event.pointerType === "touch") return;
      const edge = box.current?.getBoundingClientRect();
      if (!edge) return;
      const near =
        (event.clientX >= edge.left - RAIL_PEEK_DISTANCE && event.clientX <= edge.right + RAIL_PEEK_DISTANCE &&
          event.clientY >= edge.top - RAIL_PEEK_DISTANCE && event.clientY <= edge.bottom + RAIL_PEEK_DISTANCE) ||
        (peeking.current && event.target instanceof Element &&
          Boolean(event.target.closest("[data-radix-popper-content-wrapper]")));
      if (near === peeking.current) {
        window.clearTimeout(timer);
        timer = 0;
        return;
      }
      if (timer) return;
      timer = window.setTimeout(() => {
        timer = 0;
        setPeek(near);
      }, near ? 60 : 250);
    };
    window.addEventListener("pointermove", onMove);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.clearTimeout(timer);
    };
  }, []);

  const height = peek ? panelHeight || railHeight : railHeight;
  return (
    <div className="relative m-2 ml-0 w-10 shrink-0 self-start" style={{ height: railHeight || undefined }}>
      <aside
        ref={box}
        aria-label="Session Controls"
        data-peek={peek}
        onFocus={() => setPeek(true)}
        onBlur={(event) => {
          if (!box.current?.contains(event.relatedTarget as Node | null)) setPeek(false);
        }}
        className="bg-sidebar dark:bg-black text-sidebar-foreground absolute top-0 right-0 z-30 max-h-[calc(100svh-1rem)] overflow-x-hidden overflow-y-auto rounded-xl shadow-lg dark:shadow-none transition-[width,height] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none"
        style={{ width: peek ? "15rem" : "2.5rem", height: height || undefined }}
      >
        <div
          ref={railRef}
          aria-hidden={peek || undefined}
          className={cn("absolute top-0 right-0 flex w-10 flex-col items-center gap-1 py-2 transition-opacity duration-150", peek && "pointer-events-none opacity-0")}
        >
          {rail}
        </div>
        {mounted ? (
          <div
            ref={panelRef}
            inert={!peek}
            className={cn("absolute top-0 right-0 flex w-60 flex-col p-3 transition-opacity duration-200 starting:opacity-0", peek ? "opacity-100 delay-75" : "pointer-events-none opacity-0")}
          >
            {panel}
          </div>
        ) : null}
      </aside>
    </div>
  );
}

function storeOpen(open: boolean) {
  try {
    window.localStorage.setItem(PANEL_KEY, open ? "open" : "closed");
  } catch {
    // Private windows and blocked storage just forget the choice.
  }
}

// A panel row: small text, the width of the panel. Phone sheets compact this in styles.css.
const ROW = "session-panel-row h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11";
/**
 * The session's own column: who it is, Chat or Trajectory, and its controls.
 * Docked at the chat's right edge and open by default; closed, it leaves a
 * slim rail. On a phone it is a sheet the chat header opens.
 */
export function SessionPanel({
  api,
  session,
  profiles,
  pool,
  status,
  statusError = false,
  refreshSignal,
  onStatus,
  onSessionUpdated,
  onOpenSettings,
  onHistoryCleared,
  room,
  todo = "",
  view,
  onViewChange,
  sheetOpen,
  onSheetOpenChange,
  knocks = null,
}: {
  api: EngineApi;
  session: Session;
  profiles: Profile[];
  /** Who the agents are (pictures and persona names), by name. */
  pool: readonly AgentPoolEntry[];
  usage?: string | null;
  status?: string | null;
  statusError?: boolean;
  refreshSignal?: number;
  onStatus: (message: string) => void;
  /** `failed`: the session is read back after a change that did not apply; it still runs what it ran. */
  onSessionUpdated: (session: Session) => void;
  onOpenSettings: () => void;
  /** Called once the engine has cleared the history; resets the open thread. */
  onHistoryCleared?: () => Promise<void>;
  /** Select a member for session tools without changing who receives the room draft. */
  room?: { picker: ReactNode; openChat: () => void };
  /** The agent's latest todo block (`latestTodoBlock`), shown as a card under the panel; empty when it has none. */
  todo?: string;
  view: SessionView;
  onViewChange: (view: SessionView) => void;
  /** The phone sheet, opened from the chat header. */
  sheetOpen: boolean;
  onSheetOpenChange: (open: boolean) => void;
  /** What rings and was missed on this folder's device; null when the folder has no network, and no Knocks row. */
  knocks?: { ringing: number; missed: number } | null;
}) {
  const isMobile = useIsMobile(SIDEBAR_BREAKPOINT);
  const hasFolder = Boolean(session.workspace);
  const plugins = usePlugins();
  // Plugin tabs follow kollab's own; a plugin tab that needs a folder hides with Code Editor.
  const views: readonly ViewTab[] = [
    ...VIEWS.filter(([id]) => hasFolder || !FOLDER_VIEWS.includes(id)),
    ...(room ? [] : pluginViews(plugins, hasFolder)),
  ];
  const [open, setOpen] = useState(storedOpen);
  const opener = useRef<HTMLElement | null>(null);
  const [mode, setMode] = useState(() =>
    normalizeApprovalMode(session.approval_mode),
  );
  const [approvalOptionsOpen, setApprovalOptionsOpen] = useState(false);
  const [contextCardHost, setContextCardHost] = useState<HTMLDivElement | null>(null);
  const [knocksCardHost, setKnocksCardHost] = useState<HTMLDivElement | null>(null);
  const [mcp, setMcp] = useState<SessionMcp | null>(null);
  const [mcpDefinitions, setMcpDefinitions] = useState<
    Record<string, McpServerConfig>
  >({});
  const [mcpLoadSessionId, setMcpLoadSessionId] = useState(session.session_id);
  const [sessionMcpLoad, setSessionMcpLoad] = useState<"loading" | "error" | "success">("loading");
  const [sessionMcpError, setSessionMcpError] = useState("");
  const [definitionsLoad, setDefinitionsLoad] = useState<"loading" | "error" | "success">("loading");
  const [definitionsError, setDefinitionsError] = useState("");
  const latestMcpLoad = useRef(0);
  const activeSessionId = useRef(session.session_id);
  activeSessionId.current = session.session_id;
  // By chat and server: what is being done to it now, and why its last Connect or Disconnect failed.
  const [mcpBusy, setMcpBusy] = useState<Record<string, string>>({});
  const [mcpFailures, setMcpFailures] = useState<Record<string, string>>({});
  const mcpKey = (serverName: string) => `${session.session_id} ${serverName}`;
  const busyWith = (serverName: string, label: string) => setMcpBusy((all) => ({ ...all, [mcpKey(serverName)]: label }));
  const [mcpOpen, setMcpOpen] = useState(false);
  const [pendingMcpDelete, setPendingMcpDelete] = useState<string | null>(null);
  const [mcpDraft, setMcpDraft] = useState<{
    original: string | null;
    name: string;
    type: "stdio" | "http";
    command: string;
    description: string;
    enabled: boolean;
    env: string;
  } | null>(null);

  const fail = useCallback(
    (error: unknown) =>
      onStatus(error instanceof Error ? error.message : String(error)),
    [onStatus],
  );

  const loadMcp = useCallback(async (sessionId = activeSessionId.current) => {
    if (sessionId !== activeSessionId.current) return;
    const loadId = ++latestMcpLoad.current;
    const currentLoad = () => loadId === latestMcpLoad.current;
    setMcpLoadSessionId(sessionId);
    setMcp(null);
    setMcpDefinitions({});
    setSessionMcpLoad("loading");
    setDefinitionsLoad("loading");
    setSessionMcpError("");
    setDefinitionsError("");

    const loadSession = api.getSessionMcp(sessionId).then(
      (value) => {
        if (!currentLoad()) return;
        setMcp(value);
        setSessionMcpLoad("success");
      },
      (error: unknown) => {
        if (!currentLoad()) return;
        setMcp(null);
        setSessionMcpError(errorText(error));
        setSessionMcpLoad("error");
      },
    );
    const loadDefinitions = api.listMcpServers().then(
      (value) => {
        if (!currentLoad()) return;
        setMcpDefinitions(value.servers || {});
        setDefinitionsLoad("success");
      },
      (error: unknown) => {
        if (!currentLoad()) return;
        setMcpDefinitions({});
        setDefinitionsError(errorText(error));
        setDefinitionsLoad("error");
      },
    );
    await Promise.all([loadSession, loadDefinitions]);
  }, [api]);

  useEffect(() => {
    setMode(normalizeApprovalMode(session.approval_mode));
  }, [session.approval_mode]);

  useEffect(() => {
    void loadMcp(session.session_id);
  }, [loadMcp, session.session_id]);

  const mcpAuthorization = useMcpAuthorization(api, session.session_id, async (id) => {
    await loadMcp(id);
    onStatus("MCP server connected");
  }, onStatus, mcpOpen);


  const changeMode = async (next: string) => {
    // Optimistic so the Select reflects the click immediately; reconciled with
    // whatever the daemon reports back.
    setMode(next);
    try {
      const response = await api.setApprovalMode(session.session_id, next);
      const resolved = normalizeApprovalMode(response.mode || next);
      setMode(resolved);
      onStatus(`Approval mode: ${formatApprovalMode(resolved)}`);
    } catch (error) {
      setMode(normalizeApprovalMode(session.approval_mode));
      fail(error);
    }
  };

  const toggleMcp = async (serverName: string, connected: boolean) => {
    const failed = (reason: string) => setMcpFailures((all) => ({ ...all, [mcpKey(serverName)]: reason }));
    failed("");
    busyWith(serverName, connected ? "Disconnecting…" : "Connecting…");
    try {
      let reason = "";
      if (connected) await api.disconnectMcp(session.session_id, serverName);
      else {
        const result = await api.connectMcp(session.session_id, serverName);
        if (result.status === "auth_required") {
          await mcpAuthorization.begin(serverName, session.session_id);
          return;
        }
        if (result.status !== "connected") reason = `Did not start. ${result.error ?? ""}`.trim();
      }
      failed(reason);
      await loadMcp();
      if (!reason) onStatus(`${serverName}: ${connected ? "disconnected" : "connected"}`);
    } catch (error) {
      failed(mcpAuthorization.errorMessage(error, errorText(error)));
      if (connected) await loadMcp(session.session_id);
    } finally {
      busyWith(serverName, "");
    }
  };

  const startEditServer = (name: string, definition: McpServerConfig) => {
    setMcpDraft({
      original: name,
      name,
      type: definition.type === "http" ? "http" : "stdio",
      command: definition.type === "http" ? definition.url || "" : definition.command || "",
      description: definition.description || "",
      enabled: definition.enabled ?? true,
      env: definition.env
        ? Object.entries(definition.env)
            .map(([k, v]) => `${k}=${v}`)
            .join("\n")
        : "",
    });
  };

  const saveServer = async () => {
    if (!mcpDraft || !activeMcpLoad || definitionsLoad !== "success") return;
    const env: Record<string, string> = {};
    for (const line of mcpDraft.env.split("\n")) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      const eq = trimmed.indexOf("=");
      if (eq > 0) env[trimmed.slice(0, eq)] = trimmed.slice(eq + 1);
    }
    const body = {
      type: mcpDraft.type,
      ...(mcpDraft.type === "http" ? { url: mcpDraft.command } : { command: mcpDraft.command }),
      description: mcpDraft.description,
      enabled: mcpDraft.enabled,
      env,
    };
    try {
      if (mcpDraft.original) {
        await api.updateMcpServer(mcpDraft.original, body);
      } else {
        await api.createMcpServer({ name: mcpDraft.name, ...body });
      }
      setMcpDraft(null);
      await loadMcp();
      onStatus(
        mcpDraft.original
          ? `${mcpDraft.name}: updated`
          : `${mcpDraft.name}: added`,
      );
    } catch (error) {
      onStatus(mcpSettingsError(error, error instanceof Error ? error.message : String(error)));
    }
  };

  const deleteServer = async (serverName: string) => {
    if (!activeMcpLoad || definitionsLoad !== "success") return;
    busyWith(serverName, "…");
    try {
      await api.deleteMcpServer(serverName);
      await loadMcp();
      onStatus(`${serverName}: deleted`);
    } catch (error) {
      fail(error);
    } finally {
      busyWith(serverName, "");
    }
  };

  const changeProfile = async (choice: ModelChoice) => {
    try {
      const updated = await applyModelChoice(api, session, choice);
      onSessionUpdated(updated);
    } catch (error) {
      // What runs now: shown, and the notice of a failed New Session pick follows it.
      if (error instanceof PickError && error.session) onSessionUpdated(error.session);
      fail(error);
    }
  };

  const clearHistory = async () => {
    if (room || !onHistoryCleared) return;
    try {
      await api.clearHistory(session.session_id);
      await onHistoryCleared();
    } catch (error) {
      fail(error);
    }
  };

  const activeMcpLoad = mcpLoadSessionId === session.session_id;
  const visibleSessionMcp = activeMcpLoad ? mcp : null;
  const visibleMcpDefinitions = activeMcpLoad ? mcpDefinitions : {};
  const visibleSessionMcpLoad = activeMcpLoad ? sessionMcpLoad : "loading";
  const visibleDefinitionsLoad = activeMcpLoad ? definitionsLoad : "loading";
  const servers = Object.entries(visibleSessionMcp?.servers || {});
  const configuredServerNames = Object.keys(visibleMcpDefinitions);
  const sessionOnlyServerNames = servers
    .map(([name]) => name)
    .filter((name) => visibleDefinitionsLoad === "success" && !configuredServerNames.includes(name));
  const allServerNames = Array.from(
    new Set([...configuredServerNames, ...servers.map(([name]) => name)]),
  );
  const sessionLabel = sessionHeading(
    session,
    pool.find((agent) => agent.name === session.identity)?.display_name,
  );
  const connectedCount = visibleSessionMcpLoad === "success" ? servers.filter(
    ([, info]) => info.status === "connected",
  ).length : null;
  const mcpSummary = [
    visibleDefinitionsLoad === "success"
      ? `${configuredServerNames.length} global`
      : "global unavailable",
    visibleSessionMcpLoad === "success" && visibleDefinitionsLoad === "success"
      ? `${sessionOnlyServerNames.length} session-only`
      : "session-only unknown",
  ].join(" · ");

  const toggle = (next: boolean) => {
    setOpen(next);
    storeOpen(next);
  };
  // The knock notice's View opens this chat's Knocks card (#3075): the panel or the phone's sheet comes out first.
  useEffect(() => {
    const show = () => (isMobile ? onSheetOpenChange(true) : toggle(true));
    if (knocksOpenPending(session.session_id)) show();
    const onOpen = (event: Event) => {
      if ((event as CustomEvent<string>).detail === session.session_id) show();
    };
    window.addEventListener(KNOCKS_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(KNOCKS_OPEN_EVENT, onOpen);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- toggle and the sheet setter are stable in effect
  }, [session.session_id, isMobile]);
  // A dialog opens over the chat; on a phone the sheet steps aside for it.
  const openDialog = (show: () => void) => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    onSheetOpenChange(false);
    show();
  };
  // Closing a dialog returns focus to the row that opened it, while it is shown.
  const restoreFocus = (event: Event) => {
    if (!opener.current?.isConnected) return;
    event.preventDefault();
    opener.current.focus();
  };

  const body = (action: ReactNode, cardSurface: "sheet" | "panel" | "peek" = "peek") => (
    <div className={cn("flex min-w-0 flex-col text-xs", cardSurface === "sheet" ? "gap-2 md:gap-3" : "gap-3")}>
      <div className="flex min-w-0 items-start gap-1">
        <div className="min-w-0 flex-1">
          {room ? room.picker : <>
            <h2 className="break-words text-sm font-semibold">{sessionLabel}</h2>
            <TooltipProvider>
              <HoverHelp text={session.session_id} className="text-muted-foreground min-w-0 truncate">
                {formatSessionName(session.name, session.session_id)}
              </HoverHelp>
            </TooltipProvider>
          </>}
        </div>
        {action}
      </div>
      {session.acp_waiting && <p className="text-amber-600">Waiting for Approval</p>}
      {status && <p className={statusError ? "text-destructive break-words" : "text-muted-foreground break-words"}>{status}</p>}
      <div className="flex flex-col gap-0.5" role="group" aria-label="Session view">
        {views.map(([id, label, Icon]) => (
          <MenuHoverCard key={id} card={viewCard(id, label, Icon)} shortcut={VIEW_SHORTCUTS[id]}>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={view === id}
              data-testid={`${id}-tab`}
              onClick={() => {
                onViewChange(id);
                onSheetOpenChange(false);
              }}
              className={cn(ROW, view === id && "bg-accent text-accent-foreground font-medium")}
            >
              <Icon className="size-3.5" />
              <span>{label}</span>
            </Button>
          </MenuHoverCard>
        ))}
      </div>
      {session.device && !session.workspace ? (
        <p role="status" className="text-muted-foreground text-xs">
          The remote agent has not reported a working directory. Code Editor, Git, and Terminal are unavailable.
        </p>
      ) : null}
      <Separator />
      <div className="flex min-w-0 flex-col gap-0.5">
        <ModelPicker
          api={api}
          // An agent on another computer resolves picks against that computer's profiles, not these (#2296).
          profiles={session.device ? [] : profiles}
          value={{
            profile: session.profile || profiles[0]?.name || "default",
            model: session.model || "",
            effort: session.effort || "",
          }}
          onPick={(choice) => void changeProfile(choice)}
          disabled={!session.device && !profiles.length}
          row
          icon={<CpuFilled className="size-3.5" />}
          className={ROW}
          folder={session.workspace || ""}
          session={session.device ? session.session_id : ""}
          wrapTrigger={(trigger, pickerOpen) => (
            <MenuHoverCard card={MENU_CARDS.model} off={pickerOpen}>
              {trigger}
            </MenuHoverCard>
          )}
        />
      </div>
      <MenuHoverCard card={mode === "trust_all" ? MENU_CARDS.approvalOpen : MENU_CARDS.approval} off={approvalOptionsOpen}>
        <div className="flex min-w-0 flex-col gap-0.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label={`Approval mode: ${formatApprovalMode(mode)}`}
            aria-expanded={approvalOptionsOpen}
            aria-controls="approval-mode-options"
            className={cn(ROW, approvalOptionsOpen && "bg-accent text-accent-foreground")}
            onClick={() => setApprovalOptionsOpen((isOpen) => !isOpen)}
          >
            {mode === "trust_all" ? <ShieldSlashFilled className="size-3.5 text-amber-500" /> : <ShieldTickFilled className="size-3.5" />}
            <span className={mode === "trust_all" ? "text-amber-500" : undefined}>{formatApprovalMode(mode)}</span>
          </Button>
          {approvalOptionsOpen ? (
            <div id="approval-mode-options" role="group" aria-label="Approval mode" className="bg-foreground/[0.04] flex flex-col gap-0.5 rounded-lg p-1">
              {APPROVAL_MODE_OPTIONS.map(({ value, label }) => (
                <Button
                  key={value}
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-pressed={mode === value}
                  className={cn(ROW, "pl-7", mode === value && "text-foreground font-medium")}
                  onClick={() => {
                    setApprovalOptionsOpen(false);
                    if (value !== mode) void changeMode(value);
                  }}
                >
                  <span>{label}</span>
                  {mode === value ? <span className="ml-auto"><TickCircleFilled className="text-highlight size-3.5" /></span> : null}
                </Button>
              ))}
            </div>
          ) : null}
        </div>
      </MenuHoverCard>
      {[
        session.approval_mode_warning,
        session.persistence_warning,
        session.deletion_warning,
      ].some(Boolean) ? (
        <div className="flex flex-col gap-1">
          {[
            session.approval_mode_warning,
            session.persistence_warning,
            session.deletion_warning,
          ]
            .filter(Boolean)
            .map((warning) => (
              <p key={warning} className="text-destructive text-xs">
                {warning}
              </p>
            ))}
        </div>
      ) : null}
      <Separator />
      <div className="flex flex-col gap-0.5">
        <MenuHoverCard card={MENU_CARDS.mcp}>
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => { setMcpOpen(true); setMcpFailures({}); void loadMcp(); })}>
            <ElectricityFilled className="size-3.5" /><span>MCP Servers</span>
            <span className="text-muted-foreground ml-auto tabular-nums" title={mcpSummary}>
              {connectedCount === null ? "?" : connectedCount}/{allServerNames.length}
            </span>
          </Button>
        </MenuHoverCard>
        {!room && <PluginMenuRows rowClassName={ROW} onOpen={openDialog} />}
        <MenuHoverCard card={MENU_CARDS.settings}>
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(onOpenSettings)}>
            <Setting2Filled className="size-3.5" /><span>Settings</span>
          </Button>
        </MenuHoverCard>
        {room ? (
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(room.openChat)}>
            <MessageTextFilled className="size-3.5" /><span>Open Direct Chat</span>
          </Button>
        ) : onHistoryCleared && <MenuHoverCard card={MENU_CARDS.newChat}>
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => void clearHistory()}>
            <MessageAddFilled className="size-3.5" /><span>New Chat</span>
          </Button>
        </MenuHoverCard>}
        <SessionContextMeter api={api} sessionId={session.session_id} refreshSignal={refreshSignal} cardHost={contextCardHost} cardSurface={cardSurface} />
        {knocks ? (
          <SessionKnocks api={api} sessionId={session.session_id} counts={knocks} cardHost={cardSurface === "panel" ? knocksCardHost : null} cardSurface={cardSurface} />
        ) : null}
      </div>
    </div>
  );

  return (
    <>
      <span className="sr-only" role={statusError ? "alert" : "status"}>{status || (session.acp_waiting ? "Waiting for Approval" : "")}</span>
      {isMobile ? (
        <Sheet open={sheetOpen} onOpenChange={onSheetOpenChange}>
          <SheetContent side="right" data-session-controls-sheet className="bg-sidebar dark:bg-black top-2 right-2 bottom-auto h-auto max-h-[calc(100%-1rem)] w-[calc(18rem+var(--safe-right))] max-w-[85vw] gap-0 overflow-y-auto rounded-xl p-4 pt-10 pointer-coarse:pt-14 shadow-lg dark:shadow-none">
            <SheetTitle className="sr-only">Session Controls</SheetTitle>
            <SheetDescription className="sr-only">{sessionLabel}</SheetDescription>
            {body(null, "sheet")}
            {todo ? <TodoCard block={todo} className="bg-sidebar-accent mt-3 shadow-none" /> : null}
          </SheetContent>
        </Sheet>
      ) : open ? (
        // One column that scrolls as a whole when the window is short: the panel keeps its height, so no row is
        // squeezed out of reach, and the card below it is reached by scrolling the column (#973). A scroll box cuts
        // off what is drawn outside its edge, so this one carries padding for the shadows (8px at the sides, 24px
        // below) and the negative margin that leaves the panel and the card where they were: the column still
        // takes 248px beside the chat, 240px of it the panel's own width.
        <div className="mt-2 -ml-2 flex max-h-[calc(100%-0.5rem)] w-64 shrink-0 flex-col gap-2 self-start overflow-y-auto px-2 pb-6">
          <aside aria-label="Session Controls" className="bg-sidebar dark:bg-black text-sidebar-foreground flex shrink-0 flex-col rounded-xl p-3 shadow-lg dark:shadow-none">
            {body(
              <TooltipIconButton tooltip="Hide Session Panel" side="left" className="text-muted-foreground size-7 shrink-0 p-1.5" onClick={() => toggle(false)}>
                <SidebarRightFilled className="size-4" />
              </TooltipIconButton>,
              "panel",
            )}
          </aside>
          <div ref={setContextCardHost} />
          <div ref={setKnocksCardHost} />
          {todo ? <TodoCard block={todo} /> : null}
        </div>
      ) : (
        <FoldedRail
          panel={body(
            <TooltipIconButton tooltip="Keep Session Panel Open" side="left" className="text-muted-foreground size-7 shrink-0 p-1.5" onClick={() => toggle(true)}>
              <SidebarRightFilled className="size-4" />
            </TooltipIconButton>,
            "peek",
          )}
          rail={
            <>
              <TooltipIconButton tooltip="Show Session Panel" side="left" className="size-7 p-1.5" onClick={() => toggle(true)}>
                {statusError ? <InfoCircleFilled className="text-destructive size-4" /> : <SidebarRightFilled className="size-4" />}
              </TooltipIconButton>
              {views.map(([id, label, Icon]) => (
                <MenuHoverCard key={id} card={viewCard(id, label, Icon)} shortcut={VIEW_SHORTCUTS[id]}>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={label}
                    aria-pressed={view === id}
                    data-testid={`${id}-tab`}
                    className={cn("size-7 p-1.5", view === id ? "bg-accent text-accent-foreground" : "text-muted-foreground")}
                    onClick={() => onViewChange(id)}
                  >
                    <Icon className="size-4" />
                  </Button>
                </MenuHoverCard>
              ))}
            </>
          }
        />
      )}

      {/* MCP servers */}
      <Dialog
        open={mcpOpen}
        onOpenChange={(open) => {
          setMcpOpen(open);
          if (open) void loadMcp();
        }}
      >
        <DialogContent className="sm:max-w-lg" onCloseAutoFocus={restoreFocus}>
          <DialogHeader>
            <DialogTitle>MCP Servers</DialogTitle>
            <DialogDescription>
              {connectedCount === null ? "Connection status unavailable" : `${connectedCount} connected`} · {mcpSummary}.
              Tool access is scoped to this session.
            </DialogDescription>
          </DialogHeader>
          {mcpAuthorization.authorization ? <div role="status" className="flex flex-wrap items-center gap-2 text-sm">
            <span>Waiting for sign-in to {mcpAuthorization.authorization.server}.</span>
            {mcpAuthorization.authorization.scopes.length ? <span className="break-all">Requested access: {mcpAuthorization.authorization.scopes.join(", ")}.</span> : <span>Review requested access on the sign-in page.</span>}
            <a href={mcpAuthorization.authorization.url} target="_blank" rel="noreferrer" className="underline">Open Sign-In Page</a>
            <Button type="button" size="sm" variant="outline" onClick={() => void mcpAuthorization.cancel()}>Cancel</Button>
          </div> : null}
          <div className="flex flex-col gap-2" aria-live="polite">
            {visibleSessionMcpLoad === "loading" ? (
              <p className="text-muted-foreground text-sm">Loading session MCP status…</p>
            ) : visibleSessionMcpLoad === "error" ? (
              <p className="text-destructive text-sm">Session MCP status unavailable: {sessionMcpError}</p>
            ) : null}
            {visibleDefinitionsLoad === "loading" ? (
              <p className="text-muted-foreground text-sm">Loading global MCP definitions…</p>
            ) : visibleDefinitionsLoad === "error" ? (
              <p className="text-destructive text-sm">Global MCP definitions unavailable: {definitionsError}</p>
            ) : null}
            {visibleSessionMcpLoad === "error" || visibleDefinitionsLoad === "error" ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                aria-label="Retry MCP data"
                onClick={() => void loadMcp()}
              >
                <RefreshFilled className="size-4" />
                Retry MCP data
              </Button>
            ) : null}
          </div>
          <div className="-mr-3 max-h-[50vh] overflow-y-auto">
            <div className="flex flex-col gap-2 pr-3">
              {allServerNames.length ? (
                allServerNames.map((name) => {
                  const info = visibleSessionMcp?.servers?.[name];
                  const definition = visibleMcpDefinitions[name] || {};
                  // The engine only edits and removes servers in the global MCP
                  // config; a server an agent brought along is not listed there.
                  const editable = configuredServerNames.includes(name);
                  const canEstablishOwnership = visibleDefinitionsLoad === "success";
                  const connected = visibleSessionMcpLoad === "success" && info?.status === "connected";
                  const signingIn = mcpAuthorization.authorization?.server === name;
                  const tools = Array.isArray(info?.tools) ? info.tools : [];
                  const toolCount = info?.tool_count || tools.length || 0;
                  const labels = Array.isArray(info?.tool_details) ? info.tool_details.filter((tool) => tool && typeof tool.display_name === "string") : [];
                  const toolNames = labels.length ? labels.map((tool) => tool.display_name) : tools.map((tool) =>
                    typeof tool === "string"
                      ? tool
                      : String((tool as Record<string, unknown>).name || "tool"),
                  );
                  const toolNameList = [
                    toolNames.slice(0, 8).join(", "),
                    toolNames.length > 8 ? `+${toolNames.length - 8} more` : "",
                  ]
                    .filter(Boolean)
                    .join(", ");
                  const failure = mcpFailures[mcpKey(name)];
                  const busy = mcpBusy[mcpKey(name)];
                  const stopFailed = info?.error_code === "server_stop_failed";
                  const toolSummary = [
                    `${toolCount} ${toolCount === 1 ? "tool" : "tools"}`,
                    toolNameList,
                    failure || signingIn ? "" : info?.error,
                  ]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <div
                      key={name}
                      className="flex flex-col gap-2 rounded-lg bg-muted/30 p-3"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex min-w-0 flex-1 flex-col gap-1">
                          <span className="truncate text-sm font-medium">
                            {name}
                          </span>
                          {definition.description ? (
                            <span className="text-muted-foreground text-xs">
                              {definition.description}
                            </span>
                          ) : null}
                          <span className="text-muted-foreground text-xs">
                            {editable
                              ? "Global configuration"
                              : canEstablishOwnership
                                ? "Session only · no global definition"
                                : visibleDefinitionsLoad === "error"
                                  ? "Global configuration unavailable · ownership unknown"
                                  : "Checking global configuration…"}
                          </span>
                          {/* A long command path must wrap anywhere, or its
                              width pushes the dialog past a phone screen. */}
                          {definition.command || definition.url ? (
                            <span className="text-muted-foreground flex items-start gap-1 text-[0.6875rem] break-all">
                              <Code1Filled className="mt-0.5 size-3 shrink-0" />
                              {definition.command || definition.url?.split("?")[0]}
                            </span>
                          ) : null}
                        </div>
                        <span
                          className={cn(
                            "shrink-0 text-xs",
                            connected ? "text-foreground font-medium" : "text-muted-foreground",
                          )}
                        >
                          {signingIn
                            ? "Signing in…"
                            : visibleSessionMcpLoad !== "success"
                            ? "Unknown"
                            : stopFailed
                              ? "Stop Failed"
                            : connected
                              ? "Connected"
                              : "Offline"}
                        </span>
                      </div>
                      <p className="text-muted-foreground text-xs">
                        {visibleSessionMcpLoad !== "success"
                          ? "Session tools unavailable"
                          : toolSummary}
                      </p>
                      {failure ? <p role="alert" className="text-destructive text-xs break-words">{failure}</p> : null}
                      <div className="flex items-center justify-end gap-1">
                        {editable || !canEstablishOwnership ? (
                          <>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Edit ${name}`}
                              disabled={!canEstablishOwnership || !editable || !!busy || mcpAuthorization.authorization !== null}
                              onClick={() => startEditServer(name, definition)}
                            >
                              <Edit2Filled className="size-4" />
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Delete ${name}`}
                              disabled={!canEstablishOwnership || !editable || !!busy || mcpAuthorization.authorization !== null}
                              onClick={() => setPendingMcpDelete(name)}
                            >
                              <TrashFilled className="size-4" />
                            </Button>
                          </>
                        ) : null}
                        <Button
                          type="button"
                          size="sm"
                          variant={connected ? "outline" : "default"}
                          disabled={!!busy || mcpAuthorization.authorization !== null || visibleSessionMcpLoad !== "success"}
                          onClick={() => void toggleMcp(name, connected || stopFailed)}
                        >
                          {busy || (stopFailed ? "Retry Disconnect" : connected ? "Disconnect" : "Connect")}
                        </Button>
                      </div>
                    </div>
                  );
                })
              ) : (
                <p className="text-muted-foreground text-sm">
                  {visibleSessionMcpLoad === "success" && visibleDefinitionsLoad === "success"
                    ? "No MCP servers configured."
                    : "No MCP servers are currently available to display."}
                </p>
              )}
            </div>
          </div>
          {mcpDraft ? (
            <div className="flex flex-col gap-2 rounded-lg bg-muted/30 p-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold">
                  {mcpDraft.original ? `Edit ${mcpDraft.original}` : "Add Server"}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setMcpDraft(null)}
                >
                  Cancel
                </Button>
              </div>
              <Input
                aria-label="Server name"
                placeholder="name (e.g. github)"
                value={mcpDraft.name}
                disabled={Boolean(mcpDraft.original)}
                onChange={(e) =>
                  setMcpDraft({ ...mcpDraft, name: e.target.value })
                }
              />
              <label className="text-sm">Transport
                <select aria-label="Transport" className="w-full rounded-md border bg-background p-2" value={mcpDraft.type} onChange={(e) => setMcpDraft({ ...mcpDraft, type: e.target.value as "stdio" | "http", command: "" })}>
                  <option value="stdio">Local Process</option>
                  <option value="http">Remote HTTP</option>
                </select>
              </label>
              <Input
                aria-label={mcpDraft.type === "http" ? "Server URL" : "Server command"}
                placeholder={mcpDraft.type === "http" ? "https://example.com/mcp" : "command (e.g. npx -y @modelcontextprotocol/server-github)"}
                value={mcpDraft.command}
                onChange={(e) =>
                  setMcpDraft({ ...mcpDraft, command: e.target.value })
                }
              />
              {mcpDraft.original && visibleMcpDefinitions[mcpDraft.original]?.url_requires_reentry ? <p className="text-destructive text-xs">Re-enter the full URL without embedded credentials before saving.</p> : null}
              {mcpDraft.type === "http" ? <p className="text-muted-foreground text-xs">URL query parameters are hidden after saving and kept in this computer's credential storage. Use sign-in for credentials when available.</p> : null}
              <Input
                aria-label="Server description"
                placeholder="description"
                value={mcpDraft.description}
                onChange={(e) =>
                  setMcpDraft({ ...mcpDraft, description: e.target.value })
                }
              />
              <textarea
                className="bg-muted/50 placeholder:text-muted-foreground min-h-16 rounded-md px-2 py-1.5 text-sm"
                aria-label="Environment variables"
                placeholder={"env vars, one per line:\nGITHUB_TOKEN=…"}
                value={mcpDraft.env}
                onChange={(e) =>
                  setMcpDraft({ ...mcpDraft, env: e.target.value })
                }
              />
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={mcpDraft.enabled}
                  onChange={(e) =>
                    setMcpDraft({ ...mcpDraft, enabled: e.target.checked })
                  }
                />
                Enabled
              </label>
              <Button
                type="button"
                size="sm"
                disabled={visibleDefinitionsLoad !== "success" || !mcpDraft.command.trim() || (!mcpDraft.original && !mcpDraft.name.trim())}
                onClick={() => void saveServer()}
              >
                Save Server
              </Button>
            </div>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadMcp()}
            >
              <RefreshFilled className="size-4" />
              Refresh
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={visibleDefinitionsLoad !== "success"}
              onClick={() =>
                setMcpDraft({
                  original: null,
                  name: "",
                  type: "stdio",
                  command: "",
                  description: "",
                  enabled: true,
                  env: "",
                })
              }
            >
              <AddFilled className="size-4" />
              Add Server
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={pendingMcpDelete !== null}
        onOpenChange={(open) => !open && setPendingMcpDelete(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete This MCP Server?</AlertDialogTitle>
            <AlertDialogDescription>
              {pendingMcpDelete} will be removed from your MCP configuration.
              Sessions already connected to it keep the connection until they
              disconnect. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={definitionsLoad !== "success" || !activeMcpLoad}
              onClick={() => {
                // Read the name before clearing state; the dialog unmounts its
                // content on close.
                const name = pendingMcpDelete;
                setPendingMcpDelete(null);
                if (name) void deleteServer(name);
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

    </>
  );
}
