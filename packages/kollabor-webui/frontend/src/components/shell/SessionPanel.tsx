import { Avatar } from "@/components/agents/Avatar";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from "react";
import {
  InfoCircleFilled,
  CodeFilled,
  Hierarchy2Filled,
  EraserFilled,
  MessageTextFilled,
  SidebarRightFilled,
  Edit2Filled,
  RoutingFilled,
  AddFilled,
  RefreshFilled,
  Setting2Filled,
  ShieldTickFilled,
  ShieldSlashFilled,
  GalleryFilled,
  Code1Filled,
  TrashFilled,
  PeopleFilled,
  Routing2Filled,
} from "@aliimam/icons";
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
import { errorText } from "@/api";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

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
  onHistoryCleared,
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
  /** Called once the engine has cleared the history; resets the open thread. */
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
  const [clearOpen, setClearOpen] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const [mode, setMode] = useState(() =>
    normalizeApprovalMode(session.approval_mode),
  );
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
  const [agents, setAgents] = useState<HubAgent[] | null>(null);
  const [agentsLoading, setAgentsLoading] = useState(true);
  const [mcpBusy, setMcpBusy] = useState<string | null>(null);
  const [mcpOpen, setMcpOpen] = useState(false);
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
    void loadMcp(session.session_id);
  }, [loadMcp, session.approval_mode, session.session_id]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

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
    if (!mcpDraft || !activeMcpLoad || definitionsLoad !== "success") return;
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
    if (!activeMcpLoad || definitionsLoad !== "success") return;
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

  const clearHistory = async () => {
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
          <Button
            key={id}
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
        ))}
      </div>
      {session.device && !session.workspace ? (
        <p role="status" className="text-muted-foreground text-xs">
          The remote agent has not reported a working directory. Code Editor, Git, and Terminal are unavailable.
        </p>
      ) : null}
      <Separator />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-muted-foreground font-medium">Model and Profile</p>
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
          className="h-7 text-xs pointer-coarse:min-h-11"
          folder={session.workspace || ""}
        />
      </div>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="text-muted-foreground font-medium">Approval Mode</p>
        <Select value={mode} onValueChange={(next) => void changeMode(next)}>
          <SelectTrigger
            size="sm"
            className="h-7 w-full text-xs pointer-coarse:min-h-11"
            aria-label="Approval mode"
            title={formatApprovalMode(mode)}
          >
            {/* Trust All skips every approval prompt: an open shield says so. */}
            {mode === "trust_all" ? (
              <ShieldSlashFilled className="size-3.5 text-amber-500" />
            ) : (
              <ShieldTickFilled className="size-3.5" />
            )}
            <SelectValue>{formatApprovalMode(mode)}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            {APPROVAL_MODE_OPTIONS.map(({ value, label }) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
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
        <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => { setMcpOpen(true); void loadMcp(); })}>
          <RoutingFilled className="size-3.5" /><span>MCP Servers</span>
          <span className="text-muted-foreground ml-auto tabular-nums" title={mcpSummary}>
            {connectedCount === null ? "?" : connectedCount} connected
          </span>
        </Button>
        <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => { setHubOpen(true); void loadAgents(); })}>
          <PeopleFilled className="size-3.5" /><span>Who Is Online</span>
          <span className="text-muted-foreground ml-auto tabular-nums">{agents === null ? "…" : agents.length}</span>
        </Button>
        <PluginMenuRows rowClassName={ROW} onOpen={openDialog} />
        <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(onOpenSettings)}>
          <Setting2Filled className="size-3.5" /><span>Settings</span>
        </Button>
        <Button type="button" variant="ghost" size="sm" className={ROW} onClick={() => openDialog(() => setClearOpen(true))}>
          <EraserFilled className="size-3.5" /><span>Clear History</span>
        </Button>
      </div>
    </div>
  );

  return (
    <>
      <span className="sr-only" role={statusError ? "alert" : "status"}>{status || (session.acp_waiting ? "Waiting for Approval" : "")}</span>
      {isMobile ? (
        <Sheet open={sheetOpen} onOpenChange={onSheetOpenChange}>
          <SheetContent side="right" className="bg-sidebar top-2 right-2 bottom-auto h-auto max-h-[calc(100%-1rem)] w-72 max-w-[85vw] gap-0 overflow-y-auto rounded-xl p-4 pt-10 pointer-coarse:pt-14 shadow-lg">
            <SheetTitle className="sr-only">Session Controls</SheetTitle>
            <SheetDescription className="sr-only">{sessionLabel}</SheetDescription>
            {body(null)}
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
          {todo ? <TodoCard block={todo} /> : null}
        </div>
      ) : (
        <aside aria-label="Session Controls" className="bg-sidebar text-sidebar-foreground m-2 ml-0 flex max-h-[calc(100%-1rem)] w-10 shrink-0 flex-col items-center gap-1 self-start overflow-y-auto rounded-xl py-2 shadow-lg">
          <TooltipIconButton tooltip="Show Session Panel" side="left" className="size-7 p-1.5" onClick={() => toggle(true)}>
            {statusError ? <InfoCircleFilled className="text-destructive size-4" /> : <SidebarRightFilled className="size-4" />}
          </TooltipIconButton>
          {views.map(([id, label, Icon]) => (
            <TooltipIconButton
              key={id}
              tooltip={label}
              side="left"
              aria-pressed={view === id}
              data-testid={`${id}-tab`}
              className={cn("size-7 p-1.5", view === id ? "bg-accent text-accent-foreground" : "text-muted-foreground")}
              onClick={() => onViewChange(id)}
            >
              <Icon className="size-4" />
            </TooltipIconButton>
          ))}
        </aside>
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
                  const tools = Array.isArray(info?.tools) ? info.tools : [];
                  const toolCount = info?.tool_count || tools.length || 0;
                  const toolNames = tools.map((tool) =>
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
                  const toolSummary = [
                    `${toolCount} ${toolCount === 1 ? "tool" : "tools"}`,
                    toolNameList,
                    info?.error,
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
                          {definition.command ? (
                            <span className="text-muted-foreground flex items-start gap-1 text-[0.6875rem] break-all">
                              <Code1Filled className="mt-0.5 size-3 shrink-0" />
                              {definition.command}
                            </span>
                          ) : null}
                        </div>
                        <span
                          className={cn(
                            "shrink-0 text-xs",
                            connected ? "text-foreground font-medium" : "text-muted-foreground",
                          )}
                        >
                          {visibleSessionMcpLoad !== "success"
                            ? "Unknown"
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
                      <div className="flex items-center justify-end gap-1">
                        {editable || !canEstablishOwnership ? (
                          <>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Edit ${name}`}
                              disabled={!canEstablishOwnership || !editable || mcpBusy === name}
                              onClick={() => startEditServer(name, definition)}
                            >
                              <Edit2Filled className="size-4" />
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Delete ${name}`}
                              disabled={!canEstablishOwnership || !editable || mcpBusy === name}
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
                          disabled={mcpBusy === name || visibleSessionMcpLoad !== "success"}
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

      {/* Clear history */}
      <AlertDialog open={clearOpen} onOpenChange={setClearOpen}>
        <AlertDialogContent onCloseAutoFocus={restoreFocus}>
          <AlertDialogHeader>
            <AlertDialogTitle>Clear Conversation History?</AlertDialogTitle>
            <AlertDialogDescription>
              Removes every message from {sessionLabel}. The session keeps
              running. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => void clearHistory()}>
              Clear History
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
