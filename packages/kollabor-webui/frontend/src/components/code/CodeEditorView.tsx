import { editorShortcutEnabled } from "@/components/code/editor-shortcuts";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";
import { DocumentCopyFilled, FilterFilled, SidebarLeftFilled, SearchNormal1Filled, Setting2Filled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { openWorkspaceFile, readFileContent, rememberFileRead, fileNameOf, extensionOf } from "@/components/code/open-file";
import { WorkspacePicker, type FolderSource } from "@/components/shell/WorkspacePicker";
import { claimEditorWorkspace, invalidateEditorSession, setEditorOwner, setEditorSession } from "@/components/code/workspace-tabs";
import { codeFetch, CODE_REQUEST_SUCCEEDED_EVENT, DAEMON_OUTDATED_EVENT, getCodeSessionGeneration, isCurrentCodeSessionGeneration, setCodeRoot, setCodeSession, unwrapCodeData } from "@/lib/code-fetch";
import { cn } from "@/lib/utils";
import { GitPanel } from "@/components/code/git/GitPanel";
import { DaemonNotice, type DaemonNoticeProps } from "@/components/code/DaemonNotice";
import { isDaemonOutdated } from "@/components/terminal/terminal-env";
import { openWorkspaceDiff } from "@/components/code/open-file";
import { EditorConfigPanel } from "@/components/code/editor-config";
import { isDirty, useEditorStore } from "@/components/code/editor-store";
import { FileTree } from "@/components/code/file-tree";
import { FloatingFileSidebar, shouldHideSidebarAfterFileSelection, useFileSidebarVisibility } from "@/components/code/floating-sidebar";
import { QuickOpen } from "@/components/code/quick-open";
import { SearchPanel } from "@/components/code/search-panel";
import { SplitContainer } from "@/components/code/split-container";
import { NoticeBar } from "@/components/shell/NoticeBar";

export interface CodeEditorViewProps {
  /** The session whose daemon serves the files and git: a session opened from another computer shows that computer's. */
  sessionId: string;
  /** The session's device ("" for this computer). Tabs opened on another device are dropped like tabs from another folder. */
  device?: string;
  workspace: string;
  /** Whether this kept-mounted view is currently shown. */
  active?: boolean;
  /** "code" shows files, search and settings in the sidebar; "git" shows the git panel there. Same editor panes either way. */
  mode?: "code" | "git";
  /** True when the agent now runs the engine version after a daemon_outdated response. */
  agentIsCurrent?: boolean;
  daemonNotice: DaemonNoticeProps;
}

/** Opens a file in the active pane (git panel's "open file"). */
async function openFileInActivePane(workspace: string, absPath: string): Promise<void> {
  await openWorkspaceFile(workspace, absPath, { pin: true });
}

function SidebarToggle({
  label,
  active,
  onClick,
  children,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-xs"
      aria-label={label}
      aria-pressed={active}
      title={label}
      className={cn(active ? "bg-accent text-accent-foreground" : "text-muted-foreground")}
      onClick={onClick}
    >
      {children}
    </Button>
  );
}

/** The Code Editor view for one chat folder, docked in the chat column: file sidebar, split editor panes, quick open. */
export function CodeEditorView(props: CodeEditorViewProps) {
  const [folders, setFolders] = useState<{ path: string; branch: string }[] | null>(null);
  const [loadedContext, setLoadedContext] = useState("");
  const [selected, setSelected] = useState("");
  const [defaultFolder, setDefaultFolder] = useState("");
  const [error, setError] = useState("");
  const [outdated, setOutdated] = useState(false);
  const requestContext = JSON.stringify([props.device ?? "", props.sessionId]);
  useLayoutEffect(() => {
    setEditorSession(requestContext);
    return () => invalidateEditorSession(requestContext);
  }, [props.sessionId, requestContext]);
  useLayoutEffect(() => {
    setCodeSession(props.sessionId, true);
  }, [props.sessionId, requestContext, props.agentIsCurrent]);
  useEffect(() => {
    const onDaemonOutdated = (event: Event) => {
      const detail: unknown = (event as CustomEvent<unknown>).detail;
      if (!detail || typeof detail !== "object") return;
      const eventDetail = detail as { sessionId?: unknown; generation?: unknown };
      if (eventDetail.sessionId === props.sessionId && isCurrentCodeSessionGeneration(props.sessionId, eventDetail.generation)) {
        setOutdated(true);
      }
    };
    const onCodeRequestSucceeded = (event: Event) => {
      const detail: unknown = (event as CustomEvent<unknown>).detail;
      if (!detail || typeof detail !== "object") return;
      const eventDetail = detail as { sessionId?: unknown; generation?: unknown };
      if (eventDetail.sessionId === props.sessionId && isCurrentCodeSessionGeneration(props.sessionId, eventDetail.generation)) {
        setOutdated(false);
      }
    };
    window.addEventListener(DAEMON_OUTDATED_EVENT, onDaemonOutdated);
    window.addEventListener(CODE_REQUEST_SUCCEEDED_EVENT, onCodeRequestSucceeded);
    return () => {
      window.removeEventListener(DAEMON_OUTDATED_EVENT, onDaemonOutdated);
      window.removeEventListener(CODE_REQUEST_SUCCEEDED_EVENT, onCodeRequestSucceeded);
    };
  }, [props.sessionId]);
  useEffect(() => {
    let cancelled = false;
    const requestGeneration = getCodeSessionGeneration(props.sessionId);
    setFolders(null);
    setLoadedContext("");
    setError("");
    setOutdated(false);
    void codeFetch("/code/folders", {}, { sessionId: props.sessionId, root: "" }).then(async (response) => {
      if (!response.ok) {
        // An agent started before 0.22.0 answers 502 daemon_outdated: show the restart notice, not the generic dead end.
        const raw: unknown = await response.json().catch(() => null);
        if (isDaemonOutdated(raw)) {
          if (!cancelled && isCurrentCodeSessionGeneration(props.sessionId, requestGeneration)) setOutdated(true);
          return;
        }
        throw new Error("Could not load folders from this agent.");
      }
      const data = unwrapCodeData<{ folders: { path: string; branch: string }[]; default: string }>(await response.json());
      if (!cancelled) { setFolders(data.folders); setSelected(data.default); setDefaultFolder(data.default); setLoadedContext(requestContext); }
    }).catch(() => { if (!cancelled) setError("Could not load folders from this agent. Restart it and try again."); });
    return () => { cancelled = true; };
  }, [props.sessionId, requestContext, props.agentIsCurrent]);
  // A file opened from the chat belongs to the agent's own folder: show that one, whichever was picked before.
  const chatRoot = useEditorStore((s) => (s.pendingOpen?.sessionId === props.sessionId ? s.pendingOpen.root : ""));
  useEffect(() => {
    if (chatRoot && loadedContext === requestContext) setSelected(chatRoot);
  }, [chatRoot, loadedContext, requestContext]);
  // Keep the source stable while the picker is open; a new object would reload the folders on every render.
  const folderSource = useMemo(() => (folders ? agentFolders(folders, defaultFolder) : null), [folders, defaultFolder]);
  if (loadedContext && loadedContext !== requestContext) return <div className="p-3 text-sm text-muted-foreground">Loading folders…</div>;
  if (outdated) return <DaemonNotice {...props.daemonNotice} />;
  if (error) return <div role="alert" className="p-3 text-sm text-destructive">{error}</div>;
  if (!folderSource || !selected) return <div className="p-3 text-sm text-muted-foreground">Loading folders…</div>;
  return <CodeEditorFolder key={`${props.sessionId}:${props.device ?? ""}:${selected}`} {...props} workspace={selected} folderSource={folderSource} onFolderChange={setSelected} />;
}

const folderName = (path: string) => path.split("/").filter(Boolean).pop() || path;

/** The agent can run on another computer, so list and browse through its own endpoints. */
function agentFolders(folders: { path: string; branch: string }[], home: string): FolderSource {
  const entry = (folder: { path: string; branch: string }) => ({
    path: folder.path,
    name: folderName(folder.path),
    live: 0,
    note: folder.branch || undefined,
  });
  const own = folders.find((folder) => folder.path === home) ?? { path: home, branch: "" };
  return {
    list: async () => ({
      home: { ...entry(own), note: own.branch || "Agent Folder" },
      recent: folders.filter((folder) => folder.path !== home).map(entry),
    }),
    // The endpoint's default response is the first page; no cursor means a large directory stays bounded.
    browse: async (path) => {
      const response = await codeFetch(`/code/folders/browse?path=${encodeURIComponent(path)}`);
      const raw: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error("That folder is unavailable or cannot be read.");
      const data = unwrapCodeData<{ path: string; parent: string; folders: { name: string; path: string }[] }>(raw);
      return {
        path: data.path,
        name: folderName(data.path),
        parent: data.parent || null,
        dirs: data.folders.map((folder) => folder.name),
      };
    },
    recentLabel: "Folders",
    help: "Code Editor and Git open this folder on the agent's computer.",
    absolute: true,
  };
}

function CodeEditorFolder({
  sessionId,
  device = "",
  workspace,
  active = true,
  mode = "code",
  daemonNotice,
  folderSource,
  onFolderChange,
}: CodeEditorViewProps & {
  folderSource: FolderSource;
  onFolderChange: (path: string) => void;
}) {
  // Commit the context before passive effects in child views issue requests.
  useLayoutEffect(() => {
    setCodeSession(sessionId);
    setCodeRoot(workspace);
    setEditorOwner(device ? `${device}:${workspace}` : workspace, JSON.stringify([device, sessionId]));
  }, [sessionId, device, workspace]);
  const sidebarView = useEditorStore((s) => s.sidebarView);
  const setSidebarView = useEditorStore((s) => s.setSidebarView);
  const [quickOpenOpen, setQuickOpenOpen] = useState(false);
  const [fileFilterOpen, setFileFilterOpen] = useState(false);
  const sidebar = useFileSidebarVisibility(active && mode === "git");
  /** On a phone the list lies over the editor: a picked file closes it. */
  const picked = () => {
    if (shouldHideSidebarAfterFileSelection(sidebar)) sidebar.hide();
  };
  const rootRef = useRef<HTMLDivElement>(null);

  // Git has its own view now: a sidebar choice saved as "git" falls back to the file tree
  useEffect(() => {
    if (sidebarView === "git") setSidebarView("files");
  }, [sidebarView, setSidebarView]);

  // a reload or a closed tab would lose unsaved edits: ask the browser to confirm while any buffer is dirty
  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => {
      const dirty = [...useEditorStore.getState().fileCache.values()].some((file) => isDirty(file));
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, []);

  // tabs opened in another folder are dropped, except those with unsaved edits; the folder reaches each sibling as the `workspace` prop
  useEffect(() => {
    claimEditorWorkspace(device ? `${device}:${workspace}` : workspace);
  }, [device, workspace]);

  // A file opened from the chat. Runs after the folder check above, which would close its tab.
  const pendingOpen = useEditorStore((s) => s.pendingOpen);
  const [openFailure, setOpenFailure] = useState("");
  useEffect(() => {
    const { pendingOpen: open, activePaneId: paneId, setPendingOpen, setPendingReveal } = useEditorStore.getState();
    if (!open || open.sessionId !== sessionId || open.root !== workspace) return;
    setPendingOpen(null);
    setOpenFailure("");
    sidebar.hide();
    void openWorkspaceFile(workspace, open.path, { paneId, pin: true }).then((opened) => {
      if (!opened) setOpenFailure(fileNameOf(open.path));
      else if (open.line) setPendingReveal({ paneId, path: open.path, line: open.line, column: 1 });
    });
    // `sidebar` is a new object on every render; its `hide` only sets state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingOpen, sessionId, workspace]);

  // Tabs come back from storage as paths only. Read each one that has no text yet; a file that cannot be read
  // closes its tab, since an empty tab saved over the file would erase it. Runs after the folder check above.
  useEffect(() => {
    let cancelled = false;
    const { panes, fileCache } = useEditorStore.getState();
    for (const pane of panes) {
      for (const path of pane.openPaths) {
        if (fileCache.has(path)) continue;
        void readFileContent(workspace, path).then((read) => {
          if (cancelled) return;
          const store = useEditorStore.getState();
          if (store.fileCache.has(path)) return;
          if (read === null) {
            store.closeFile(pane.id, path);
            return;
          }
          const name = fileNameOf(path);
          const active = store.panes.find((p) => p.id === pane.id)?.activePath ?? null;
          rememberFileRead(path, read);
          store.openFile(pane.id, path, name, extensionOf(name), read.content);
          if (active && active !== path) store.setActiveFile(pane.id, active);
        });
      }
    }
    return () => {
      cancelled = true;
    };
  }, [workspace]);

  // cmd/ctrl+p toggles quick open, cmd/ctrl+shift+f toggles the search view
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey)) return;
      // the view stays mounted while hidden behind Chat; its shortcuts only work while it shows
      if (!editorShortcutEnabled()) return;
      if (e.key === "p") {
        e.preventDefault();
        setQuickOpenOpen((open) => !open);
      } else if (e.shiftKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        useEditorStore.getState().toggleSearchPanel();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Escape closes quick open
  const guardEscape = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape" || !quickOpenOpen) return;
    e.preventDefault();
    setQuickOpenOpen(false);
  };


  return (
    <div ref={rootRef} className="flex min-h-0 flex-1 flex-col overflow-hidden" data-code-view="" onKeyDown={guardEscape}>
      <div className="flex shrink-0 items-center gap-1.5 px-3 py-1.5 text-xs font-medium">
        {sidebar.narrow && (
          <SidebarToggle label="Files sidebar" active={sidebar.visible} onClick={sidebar.toggle}>
            <SidebarLeftFilled className="h-4 w-4" />
          </SidebarToggle>
        )}
        <span>{mode === "git" ? "Git" : "Code"}</span>
        <div className="w-72 min-w-0 max-w-full">
          <WorkspacePicker id="code-folder" source={folderSource} value={workspace} onChange={onFolderChange} />
        </div>
      </div>
      {openFailure && (
        <NoticeBar urgent onDismiss={() => setOpenFailure("")}>
          {openFailure} could not be opened. It may have been moved or deleted since the agent named it.
        </NoticeBar>
      )}
      <div className="relative flex min-h-0 flex-1 gap-2 overflow-hidden p-2">
        <FloatingFileSidebar visible={sidebar.visible} narrow={sidebar.narrow}>
          {mode === "git" ? (
            <GitPanel
              sessionId={sessionId}
              workspace={workspace}
              active={active}
              daemonNotice={daemonNotice}
              onOpenFile={(absPath) => void openFileInActivePane(workspace, absPath)}
              onOpenDiff={(absPath, headContent) => void openWorkspaceDiff(workspace, absPath, headContent)}
              onFileSelect={picked}
            />
          ) : (
            <>
              <div className="flex shrink-0 items-center gap-0.5 px-3 py-1">
                <SidebarToggle label="Explorer" active={sidebarView === "files"} onClick={() => setSidebarView("files")}>
                  <DocumentCopyFilled className="h-4 w-4" />
                </SidebarToggle>
                <SidebarToggle label="Search" active={sidebarView === "search"} onClick={() => setSidebarView("search")}>
                  <SearchNormal1Filled className="h-4 w-4" />
                </SidebarToggle>
                <SidebarToggle label="Settings" active={sidebarView === "config"} onClick={() => setSidebarView("config")}>
                  <Setting2Filled className="h-4 w-4" />
                </SidebarToggle>
                <SidebarToggle label="Filter Files" active={fileFilterOpen} onClick={() => setFileFilterOpen((v) => !v)}>
                  <FilterFilled className="h-4 w-4" />
                </SidebarToggle>
              </div>

              {sidebarView === "files" && <FileTree
                sessionId={sessionId}
                workspace={workspace}
                daemonNotice={daemonNotice}
                filterOpen={fileFilterOpen}
                onFileSelect={picked}
              />}
              {sidebarView === "search" && <SearchPanel workspace={workspace} onFileSelect={picked} />}
              {sidebarView === "config" && <EditorConfigPanel />}
            </>
          )}
        </FloatingFileSidebar>

        {/* On a phone the open list lies over the editor: the ends of the empty editor's text would show beside it. */}
        <div className={cn("flex min-w-0 flex-1 flex-col overflow-hidden", sidebar.narrow && sidebar.visible && "[&_[data-empty-editor]]:invisible")}>
          <SplitContainer workspace={workspace} showFilePicker={sidebar.narrow && !sidebar.visible} onOpenFiles={sidebar.toggle} />
        </div>
      </div>

      <QuickOpen open={quickOpenOpen} onClose={() => setQuickOpenOpen(false)} workspace={workspace} />
    </div>
  );
}
