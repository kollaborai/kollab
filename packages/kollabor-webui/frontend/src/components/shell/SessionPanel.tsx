import { Avatar } from "@/components/agents/Avatar";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import { AddFilled, Edit2Filled, InfoCircleFilled, RefreshFilled, SidebarRightFilled, TickCircleFilled, TrashFilled } from "@aliimam/icons";
import {
  Code1Filled,
  CodeFilled,
  CpuFilled,
  ElectricityFilled,
  GalleryFilled,
  Hierarchy2Filled,
  MessageTextFilled,
  Profile2userFilled,
  RoutingFilled,
  Setting2Filled,
  ShieldSlashFilled,
  ShieldTickFilled,
} from "@aliimam/icons";
import { MENU_CARDS, MENU_COLORS, MenuHoverCard, type MenuCard } from "@/components/shell/MenuHoverCard";
import type {
  AgentPoolEntry,
  EngineApi,
  HubAgent,
  McpServerConfig,
  ModelChoice,
  Profile,
  Session,
  SessionMcp,
} from "@/api";
import { applyModelChoice, PickError } from "@/components/shell/model-choice";
import { ModelPicker } from "@/components/shell/ModelPicker";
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
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { CliBadge } from "@/components/shell/CliBadge";
import { TodoCard } from "@/components/shell/TodoCard";
import { SIDEBAR_BREAKPOINT, useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { cliHarness } from "@/utils/cli-harness";
import { Separator } from "@/components/ui/separator";
import {
  APPROVAL_MODE_OPTIONS,
  formatApprovalMode,
  normalizeApprovalMode,
} from "@/utils/approval-mode";
import { agentStatus, bundleName } from "@/components/panels/panel-model";
import { agentName, formatSessionName, sessionHeading } from "@/utils/session-display";
import { usePlugins, type PluginViewKey } from "@/plugins/registry";
import { PluginMenuRows, pluginViews } from "@/plugins/surfaces";
import { ContextBar, ContextMeter, ProtoSessionActions, useContextModel } from "@/proto/ContextMeter";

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
  ["trajectory", "Trajectory", RoutingFilled],
  ["code", "Code Editor", CodeFilled],
  ["git", "Git", Hierarchy2Filled],
  ["terminal", "Terminal", Code1Filled],
  ["gallery", "Gallery", GalleryFilled],
] as const;

// Ctrl+` (App.tsx) is the only view with a shortcut.
const VIEW_SHORTCUTS: Partial<Record<string, string>> = { terminal: "⌃`" };

/** A view's hover card: kollab's own from MENU_CARDS, a plugin tab's from its label and icon. */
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

/** How close (px) the pointer comes to the folded rail before it opens into the panel. */
const NEAR = 32;

/**
 * The folded panel: a slim rail that opens into the whole panel while the pointer is on it or within NEAR px
 * of it, and folds back a moment after the pointer leaves. It grows left over the chat (the chat keeps its
 * width), its width and height easing together. A popup or hover card it opened keeps it open while the
 * pointer is on that popup. Keyboard focus inside opens it too. `panel` is the open panel's contents.
 */
function FoldedRail({ rail, panel }: { rail: ReactNode; panel: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  const railRef = useRef<HTMLDivElement>(null);
  const [peek, setPeek] = useState(false);
  const peeking = useRef(false);
  peeking.current = peek;
  // The panel is in the page only while open and while it fades back, so the folded rail is not a second copy.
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
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const height = (entry.target as HTMLElement).scrollHeight;
        if (entry.target === railRef.current) setRailHeight(height);
        else setPanelHeight(height);
      }
    });
    observer.current = ro;
    if (railRef.current) {
      ro.observe(railRef.current);
      setRailHeight(railRef.current.scrollHeight);
    }
    return () => ro.disconnect();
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
        (event.clientX >= edge.left - NEAR && event.clientX <= edge.right + NEAR && event.clientY >= edge.top - NEAR && event.clientY <= edge.bottom + NEAR) ||
        (peeking.current && event.target instanceof Element && Boolean(event.target.closest("[data-radix-popper-content-wrapper]")));
      if (near === peeking.current) {
        window.clearTimeout(timer);
        timer = 0;
        return;
      }
      if (timer) return;
      // A short wait to open, so a pointer passing by does not throw the panel over the chat; a longer one to close.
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
        className="bg-sidebar text-sidebar-foreground absolute top-0 right-0 z-30 max-h-[calc(100svh-1rem)] overflow-x-hidden overflow-y-auto rounded-xl shadow-lg transition-[width,height] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none"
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

// A panel row: small text, the width of the panel. 44px tall on a touch screen.
const ROW = "h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11";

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
  usage,
  status,
  statusError = false,
  onStatus,
  onSessionUpdated,
  onOpenSettings,
  todo = "",
  view,
  onViewChange,
  sheetOpen,
  onSheetOpenChange,
}: {
  api: EngineApi;
  session: Session;
  profiles: Profile[];
  /** Who the agents are (pictures and persona names), by name. */
  pool: readonly AgentPoolEntry[];
  usage?: string | null;
  status?: string | null;
  statusError?: boolean;
  onStatus: (message: string) => void;
  /** `failed`: the session is read back after a change that did not apply; it still runs what it ran. */
  onSessionUpdated: (session: Session) => void;
  onOpenSettings: () => void;
  /** Retained in the caller contract; history actions are prototype-only here. */
  onHistoryCleared: () => Promise<void>;
  /** The agent's latest todo block (`latestTodoBlock`), shown as a card under the panel; empty when it has none. */
  todo?: string;
  view: SessionView;
  onViewChange: (view: SessionView) => void;
  /** The phone sheet, opened from the chat header. */
  sheetOpen: boolean;
  onSheetOpenChange: (open: boolean) => void;
}) {
  const isMobile = useIsMobile(SIDEBAR_BREAKPOINT);
  const hasFolder = Boolean(session.workspace);
  const plugins = usePlugins();
  // Plugin tabs follow kollab's own; a plugin tab that needs a folder hides with Code Editor.
  const views: readonly ViewTab[] = [
    ...VIEWS.filter(([id]) => hasFolder || !FOLDER_VIEWS.includes(id)),
    ...pluginViews(plugins, hasFolder),
  ];
  const [open, setOpen] = useState(storedOpen);
  const opener = useRef<HTMLElement | null>(null);
  const [mode, setMode] = useState(() =>
    normalizeApprovalMode(session.approval_mode),
  );
  const [mcp, setMcp] = useState<SessionMcp | null>(null);
  const [mcpDefinitions, setMcpDefinitions] = useState<
    Record<string, McpServerConfig>
  >({});
  const [agents, setAgents] = useState<HubAgent[] | null>(null);
  const [agentsLoading, setAgentsLoading] = useState(true);
  const [mcpBusy, setMcpBusy] = useState<string | null>(null);
  const [mcpOpen, setMcpOpen] = useState(false);
  const contextModel = useContextModel();
  const [contextOpen, setContextOpen] = useState(false);
  const [approvalOpen, setApprovalOpen] = useState(false);
  const [pendingMcpDelete, setPendingMcpDelete] = useState<string | null>(null);
  const [mcpDraft, setMcpDraft] = useState<{
    original: string | null;
    name: string;
    command: string;
    description: string;
    enabled: boolean;
    env: string;
  } | null>(null);
  const [hubOpen, setHubOpen] = useState(false);

  const fail = useCallback(
    (error: unknown) =>
      onStatus(error instanceof Error ? error.message : String(error)),
    [onStatus],
  );

  const loadMcp = useCallback(async () => {
    try {
      const [sessionMcp, configured] = await Promise.all([
        api.getSessionMcp(session.session_id),
        api.listMcpServers().catch(() => ({ servers: {} })),
      ]);
      setMcp(sessionMcp);
      setMcpDefinitions(configured.servers || {});
    } catch (error) {
      fail(error);
      setMcp(null);
    }
  }, [api, fail, session.session_id]);

  const loadAgents = useCallback(async () => {
    setAgentsLoading(true);
    try {
      const result = await api.listHubAgents(true);
      setAgents(result.agents || []);
    } catch (error) {
      fail(error);
    } finally {
      setAgentsLoading(false);
    }
  }, [api, fail]);

  useEffect(() => {
    setMode(normalizeApprovalMode(session.approval_mode));
    void loadMcp();
  }, [loadMcp, session.approval_mode]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const changeMode = async (next: string) => {
    // Optimistic so the row reflects the click immediately; reconciled with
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
    setMcpBusy(serverName);
    try {
      if (connected) await api.disconnectMcp(session.session_id, serverName);
      else await api.connectMcp(session.session_id, serverName);
      await loadMcp();
      onStatus(`${serverName}: ${connected ? "disconnected" : "connected"}`);
    } catch (error) {
      fail(error);
    } finally {
      setMcpBusy(null);
    }
  };

  const startEditServer = (name: string, definition: McpServerConfig) => {
    setMcpDraft({
      original: name,
      name,
      command: definition.command || "",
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
    if (!mcpDraft) return;
    const env: Record<string, string> = {};
    for (const line of mcpDraft.env.split("\n")) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      const eq = trimmed.indexOf("=");
      if (eq > 0) env[trimmed.slice(0, eq)] = trimmed.slice(eq + 1);
    }
    const body = {
      type: "stdio",
      command: mcpDraft.command,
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
      fail(error);
    }
  };

  const deleteServer = async (serverName: string) => {
    setMcpBusy(serverName);
    try {
      await api.deleteMcpServer(serverName);
      await loadMcp();
      onStatus(`${serverName}: deleted`);
    } catch (error) {
      fail(error);
    } finally {
      setMcpBusy(null);
    }
  };

  const changeProfile = async (choice: ModelChoice) => {
    try {
      const updated = await applyModelChoice(api, session, choice);
      onSessionUpdated(updated);
      onStatus(`Model: ${[updated.model || choice.profile, updated.effort].filter(Boolean).join(" · ")}`);
    } catch (error) {
      // What runs now: shown, and the notice of a failed New Session pick follows it.
      if (error instanceof PickError && error.session) onSessionUpdated(error.session);
      fail(error);
    }
  };

  const servers = Object.entries(mcp?.servers || {});
  const configuredServerNames = Object.keys(mcpDefinitions);
  const allServerNames = Array.from(
    new Set([...configuredServerNames, ...servers.map(([name]) => name)]),
  );
  const sessionLabel = sessionHeading(
    session,
    pool.find((agent) => agent.name === session.identity)?.display_name,
  );
  const connectedCount = servers.filter(
    ([, info]) => info.status === "connected",
  ).length;

  const toggle = (next: boolean) => {
    setOpen(next);
    storeOpen(next);
  };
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

  const body = (action: ReactNode) => (
    <div className="flex min-w-0 flex-col gap-3 text-xs">
      <div className="flex min-w-0 items-start gap-1">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold" title={sessionLabel}>{sessionLabel}</h2>
          <p className="text-muted-foreground truncate" title={session.session_id}>
            {formatSessionName(session.name, session.session_id)}
          </p>
        </div>
        {action}
      </div>
      <CliBadge harness={cliHarness(session)} className="text-muted-foreground" />
      {session.acp_waiting && <p className="text-amber-600">Waiting for Approval</p>}
      {status && <p className={statusError ? "text-destructive break-words" : "text-muted-foreground break-words"}>{status}</p>}
      {usage && <p className="text-muted-foreground break-words tabular-nums" title="Current harness context usage">{usage}</p>}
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
      <Separator />
      {/* Model and approval mode: two unlabeled menu rows in one group (the icons say what each is; screen readers
          get "Model: ..." and "Approval mode: ..."). */}
      <div className="flex min-w-0 flex-col gap-0.5">
        <ModelPicker
          api={api}
          profiles={profiles}
          value={{
            profile: session.profile || profiles[0]?.name || "default",
            model: session.model || "",
            effort: session.effort || "",
          }}
          onPick={(choice) => void changeProfile(choice)}
          disabled={!profiles.length}
          row
          icon={<CpuFilled className="size-3.5" />}
          className={ROW}
          folder={session.workspace || ""}
          wrapTrigger={(trigger, pickerOpen) => (
            <MenuHoverCard card={MENU_CARDS.model} off={pickerOpen}>
              {trigger}
            </MenuHoverCard>
          )}
        />
        {/* Approval mode: pressing the row lists the modes inline as buttons; picking one applies it and closes the list. */}
        <MenuHoverCard card={mode === "trust_all" ? MENU_CARDS.approvalOpen : MENU_CARDS.approval}>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label={`Approval mode: ${formatApprovalMode(mode)}`}
            aria-expanded={approvalOpen}
            aria-controls="approval-mode-options"
            onClick={() => setApprovalOpen((value) => !value)}
            className={cn(ROW, approvalOpen && "bg-accent text-accent-foreground")}
          >
            {/* Trust All skips every approval prompt: an open shield says so. */}
            {mode === "trust_all" ? <ShieldSlashFilled className="size-3.5 text-amber-500" /> : <ShieldTickFilled className="size-3.5" />}
            <span className={mode === "trust_all" ? "text-amber-500" : undefined}>{formatApprovalMode(mode)}</span>
          </Button>
        </MenuHoverCard>
        {approvalOpen ? (
          <div id="approval-mode-options" role="group" aria-label="Approval mode" className="bg-foreground/[0.04] flex flex-col gap-0.5 rounded-lg p-1">
            {APPROVAL_MODE_OPTIONS.map(({ value, label }) => (
              <Button
                key={value}
                type="button"
                variant="ghost"
                size="sm"
                aria-pressed={mode === value}
                onClick={() => {
                  setApprovalOpen(false);
                  if (value !== mode) void changeMode(value);
                }}
                className={cn(ROW, "pl-7", mode === value && "text-foreground font-medium")}
              >
                <span>{label}</span>
                {/* Wrapped so the button's icon padding rule (has-[>svg]) does not undo the indent. */}
                {mode === value ? <span className="ml-auto"><TickCircleFilled className="text-highlight size-3.5" /></span> : null}
              </Button>
            ))}
          </div>
        ) : null}
      </div>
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
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => { setMcpOpen(true); void loadMcp(); })}>
            <ElectricityFilled className="size-3.5" /><span>MCP Servers</span>
            <span className="text-muted-foreground ml-auto tabular-nums">{connectedCount}/{allServerNames.length}</span>
          </Button>
        </MenuHoverCard>
        <MenuHoverCard card={MENU_CARDS.online}>
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => { setHubOpen(true); void loadAgents(); })}>
            <Profile2userFilled className="size-3.5" /><span>Who Is Online</span>
            <span className="text-muted-foreground ml-auto tabular-nums">{agents === null ? "…" : agents.length}</span>
          </Button>
        </MenuHoverCard>
        <PluginMenuRows rowClassName={ROW} onOpen={openDialog} />
        <MenuHoverCard card={MENU_CARDS.settings}>
          <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(onOpenSettings)}>
            <Setting2Filled className="size-3.5" /><span>Settings</span>
          </Button>
        </MenuHoverCard>
        <ProtoSessionActions onStatus={onStatus} />
        <ContextBar model={contextModel} open={contextOpen} onToggle={() => setContextOpen((value) => !value)} className={ROW} />
      </div>
    </div>
  );
  const contextCard = contextOpen ? <ContextMeter model={contextModel} onClose={() => setContextOpen(false)} /> : null;

  return (
    <>
      <span className="sr-only" role={statusError ? "alert" : "status"}>{status || (session.acp_waiting ? "Waiting for Approval" : "")}</span>
      {isMobile ? (
        <Sheet open={sheetOpen} onOpenChange={onSheetOpenChange}>
          <SheetContent side="right" className="bg-sidebar top-2 right-2 bottom-auto h-auto max-h-[calc(100%-1rem)] w-72 max-w-[85vw] gap-0 overflow-y-auto rounded-xl p-4 pt-10 pointer-coarse:pt-14 shadow-lg">
            <SheetTitle className="sr-only">Session Controls</SheetTitle>
            <SheetDescription className="sr-only">{sessionLabel}</SheetDescription>
            {body(null)}
            {contextCard ? <div className="bg-sidebar-accent mt-3 rounded-xl p-3">{contextCard}</div> : null}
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
          <aside aria-label="Session Controls" className="bg-sidebar text-sidebar-foreground flex shrink-0 flex-col rounded-xl p-3 shadow-lg">
            {body(
              <TooltipIconButton tooltip="Hide Session Panel" side="left" className="text-muted-foreground size-7 shrink-0 p-1.5" onClick={() => toggle(false)}>
                <SidebarRightFilled className="size-4" />
              </TooltipIconButton>,
            )}
          </aside>
          {contextCard ? <div className="bg-sidebar text-sidebar-foreground shrink-0 rounded-xl p-3 shadow-lg">{contextCard}</div> : null}
          {todo ? <TodoCard block={todo} /> : null}
        </div>
      ) : (
        <FoldedRail
          panel={
            <>
              {body(
                <TooltipIconButton tooltip="Keep Session Panel Open" side="left" className="text-muted-foreground size-7 shrink-0 p-1.5" onClick={() => toggle(true)}>
                  <SidebarRightFilled className="size-4" />
                </TooltipIconButton>,
              )}
              {contextCard ? <div className="mt-3">{contextCard}</div> : null}
            </>
          }
          rail={
            <>
          <TooltipIconButton tooltip="Show Session Panel" side="left" className="size-7 p-1.5" onClick={() => toggle(true)}>
            {statusError ? <InfoCircleFilled className="text-destructive size-4" /> : <SidebarRightFilled className="size-4" />}
          </TooltipIconButton>
          {/* The folded rail shows the same cards as the open panel, in place of one-word tooltips. */}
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
              {connectedCount} connected · {allServerNames.length} configured.
              Tool access is scoped to this session.
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-[50vh] overflow-y-auto">
            <div className="flex flex-col gap-2 pr-3">
              {allServerNames.length ? (
                allServerNames.map((name) => {
                  const info = mcp?.servers?.[name] || {
                    status: "disconnected",
                  };
                  const definition = mcpDefinitions[name] || {};
                  // The engine only edits and removes servers in the global MCP
                  // config; a server an agent brought along is not listed there.
                  const editable = configuredServerNames.includes(name);
                  const connected = info.status === "connected";
                  const tools = Array.isArray(info.tools) ? info.tools : [];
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
                          {/* A long command path must wrap anywhere, or its
                              width pushes the dialog past a phone screen. */}
                          <span className="text-muted-foreground flex items-start gap-1 text-[0.6875rem] break-all">
                            <Code1Filled className="mt-0.5 size-3 shrink-0" />
                            {definition.command || "configured by agent"}
                          </span>
                        </div>
                        <Badge
                          className="shrink-0"
                          variant={connected ? "default" : "outline"}
                        >
                          {connected ? "Connected" : "Offline"}
                        </Badge>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-muted-foreground text-xs">
                          {info.tool_count || tools.length || 0} tools
                          {info.error ? ` · ${info.error}` : ""}
                        </span>
                        <div className="flex items-center gap-1">
                          {editable ? (
                            <>
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                aria-label={`Edit ${name}`}
                                onClick={() => startEditServer(name, definition)}
                              >
                                <Edit2Filled className="size-4" />
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                aria-label={`Delete ${name}`}
                                disabled={mcpBusy === name}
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
                            disabled={mcpBusy === name}
                            onClick={() => void toggleMcp(name, connected)}
                          >
                            {mcpBusy === name
                              ? "…"
                              : connected
                                ? "Disconnect"
                                : "Connect"}
                          </Button>
                        </div>
                      </div>
                      {tools.length ? (
                        <div className="flex flex-wrap gap-1">
                          {tools.slice(0, 8).map((tool, index) => (
                            <Badge key={`${name}-${index}`} variant="secondary">
                              {typeof tool === "string"
                                ? tool
                                : String(
                                    (tool as Record<string, unknown>).name ||
                                      "tool",
                                  )}
                            </Badge>
                          ))}
                          {tools.length > 8 ? (
                            <Badge variant="secondary">+{tools.length - 8}</Badge>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  );
                })
              ) : (
                <p className="text-muted-foreground text-sm">
                  No MCP servers configured.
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
              <Input
                aria-label="Server command"
                placeholder="command (e.g. npx -y @modelcontextprotocol/server-github)"
                value={mcpDraft.command}
                onChange={(e) =>
                  setMcpDraft({ ...mcpDraft, command: e.target.value })
                }
              />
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
                disabled={!mcpDraft.command.trim() || (!mcpDraft.original && !mcpDraft.name.trim())}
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
              onClick={() =>
                setMcpDraft({
                  original: null,
                  name: "",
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

      {/* Online agents */}
      <Dialog
        open={hubOpen}
        onOpenChange={(open) => {
          setHubOpen(open);
          if (open) void loadAgents();
        }}
      >
        <DialogContent className="sm:max-w-md" onCloseAutoFocus={restoreFocus}>
          <DialogHeader>
            <DialogTitle>Who Is Online</DialogTitle>
            <DialogDescription>
              Type <code className="rounded bg-muted px-1 py-0.5">@identity message</code> to message one agent, or <code className="rounded bg-muted px-1 py-0.5">@broadcast message</code> to reach everyone.
            </DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-3">
            {agentsLoading ? (
              <p className="text-muted-foreground text-sm">Looking for online agents…</p>
            ) : agents === null ? (
              <p className="text-muted-foreground rounded-md bg-muted/30 p-4 text-sm">
                Online agent status is unavailable. Refresh to try again.
              </p>
            ) : agents.length ? (
              <details className="group rounded-md bg-muted/30">
                <summary className="text-muted-foreground flex cursor-pointer list-none items-center justify-between px-3 py-2 text-xs font-medium [&::-webkit-details-marker]:hidden">
                  <span>Online agents</span><span className="group-open:rotate-180 transition-transform">⌄</span>
                </summary>
              <ScrollArea className="max-h-56 p-2">
                <div className="flex flex-col gap-1">
                  {agents.map((agent) => {
                    const identity = String(
                      agent.identity || agent.id || agent.agent_id || "",
                    );
                    const look = pool.find((entry) => entry.name === identity);
                    return (
                      <div
                        key={String(agent.agent_id || agent.id || identity)}
                        className="flex items-center gap-3 rounded-md px-2 py-2"
                      >
                        <Avatar
                          gem={identity}
                          avatar={look?.avatar}
                          displayName={look?.display_name}
                          folder={String(agent.project || "")}
                          where={String(agent.project || "") || session.device || session.workspace}
                          caste={look?.caste}
                          color={look?.color}
                          state="idle"
                          live
                          season="auto"
                          size={28}
                        />
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center justify-between gap-2 text-sm font-medium">
                            <span className="truncate">{identity ? agentName(identity, look?.display_name) : "Agent"}</span>
                            <span className="text-muted-foreground text-xs">{agentStatus(agent.state)}</span>
                          </span>
                          <span className="text-muted-foreground block truncate text-xs">
                            {agent.agent_name ? bundleName(agent.agent_name) : agent.profile_name || "agent"}
                          </span>
                        </span>
                      </div>
                    );
                  })}
                </div>
              </ScrollArea>
              </details>
            ) : (
              <p className="text-muted-foreground rounded-md bg-muted/30 p-4 text-sm">
                No online agents are advertising a presence right now.
              </p>
            )}
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void loadAgents()}
              disabled={agentsLoading}
            >
              <RefreshFilled className="size-4" />
              Refresh Agents
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

    </>
  );
}
