import { clearDraftOwner, reportDraftDirty as reportHostDraftDirty } from "./draft-leave";
import { MetaballLoader } from "@/components/ui/metaball-loader";
/**
 * The contribution points kollab draws from the plugin registry: right-hand menu rows (SessionPanel), plugin
 * pages (App's main column), notices (above the chat, NoticeBar), plugin modals and the chat's plugin views.
 * With no plugin loaded each of them draws nothing, so the app looks exactly as it does without plugins.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from "react";
import { RefreshFilled, ComponentFilled, CloseCircleFilled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { TooltipIconButton } from "@/components/assistant-ui/tooltip-icon-button";
import { NoticeAction, NoticeBar } from "@/components/shell/NoticeBar";
import { MENU_COLORS, MenuHoverCard } from "@/components/shell/MenuHoverCard";
import { PanelDialogSurface } from "@/components/panels/PanelDialogSurface";
import { cn } from "@/lib/utils";
import { openTarget, retryPlugin } from "./loader";
import { PluginFailure, PluginMount, PluginTabs, pluginIcon } from "./mount";
import { logPluginFailure, SAFE_PLUGIN_ACTION_ERROR } from "./plugin-errors";
import {
  parsePluginViewKey,
  pluginRegistry,
  pluginViewKey,
  usePlugins,
  type PluginNotice,
  type PluginRecord,
  type PluginsSnapshot,
  type PluginViewKey,
} from "./registry";
import { isOpenTarget, useRemote, type DeclaredRow, type AgentHandoff, type WorkspaceRead, type WorkspaceDraft, type WorkspaceReview } from "./sdk";
import { VoiceSetupRing } from "@/voice/setup-ring";

/** Kollab knows this plugin is unwell: its code failed to load here, or a part of it failed in kollab. */
const unwell = (record: PluginRecord) => record.status === "failed" || record.entry.state === "error";

const validRow = (row: unknown): row is DeclaredRow =>
  Boolean(row) &&
  typeof (row as DeclaredRow).id === "string" &&
  typeof (row as DeclaredRow).label === "string" &&
  (row as DeclaredRow).label.trim() !== "" &&
  isOpenTarget((row as DeclaredRow).open);

/**
 * A menu row's count: what kollab knows first (Failed to Load, Stopped after the crash limit, Stopping),
 * otherwise the plugin's own `{text, hint}` from its `count.path` route.
 */
export function rowCount(record: PluginRecord, fetched: unknown): { text: string; hint: string } {
  if (record.status === "failed") return { text: "Failed to Load", hint: record.error ?? "" };
  if (record.entry.state === "error") return { text: "Failed to Load", hint: record.entry.error ?? "" };
  if (record.entry.services.some((service) => service.state === "crash-stopped")) return { text: "Stopped", hint: "" };
  if (record.entry.state === "stopping") return { text: "Stopping", hint: "" };
  if (record.entry.state === "stop-failed") {
    return { text: "Failed to Stop", hint: record.entry.services.find((service) => service.state === "stop-failed")?.error ?? "" };
  }
  const badge = (fetched ?? {}) as { text?: unknown; hint?: unknown };
  return {
    text: typeof badge.text === "string" ? badge.text : "",
    hint: typeof badge.hint === "string" ? badge.hint : "",
  };
}

function PluginMenuRow({
  record,
  row,
  className,
  onClick,
}: {
  record: PluginRecord;
  row: DeclaredRow;
  className: string;
  onClick: () => void;
}) {
  const count = record.contributions.menus[row.id]?.count;
  const fetched = useRemote(record.status === "ready" ? record.k : null, count?.path, {
    refreshOn: count?.refreshOn,
    everyMs: count?.everyMs,
  });
  const { text, hint } = rowCount(record, fetched.data);
  const Icon = pluginIcon(row.icon);
  // A plugin row's card: its own label and icon, and the plugin it comes from; the count hint rides under it.
  const card = { title: row.label, description: `Added by the ${record.name} plugin.`, icon: Icon, color: MENU_COLORS.tool };
  return (
    <MenuHoverCard card={card} status={hint || undefined}>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className={cn(className, "pointer-coarse:min-h-11")}
        onClick={onClick}
      >
        <Icon className="size-3.5" />
        <span className="min-w-0 truncate">{row.label}</span>
        {text ? <span className="text-muted-foreground ml-auto shrink-0 tabular-nums">{text}</span> : null}
      </Button>
    </MenuHoverCard>
  );
}

/**
 * Every enabled plugin's declared rows, sorted by plugin name, for the right-hand menu (after MCP Servers,
 * before Settings; the phone sheet shows the same list). `onOpen` is the menu's own opener, which steps the
 * phone sheet aside first.
 */
export function PluginMenuRows({ rowClassName, onOpen }: { rowClassName: string; onOpen: (open: () => void) => void }) {
  const { plugins } = usePlugins();
  const [failure, setFailure] = useState<string | null>(null);
  const failed = plugins.find((record) => record.id === failure);
  const rows = plugins.flatMap((record) =>
    (record.entry.contributes.menu ?? []).filter(validRow).map((row) => ({ record, row })),
  );
  if (!rows.length && !failed) return null;
  return (
    <>
      {rows.map(({ record, row }) => (
        <PluginMenuRow
          key={`${record.id}:${row.id}`}
          record={record}
          row={row}
          className={rowClassName}
          onClick={() => onOpen(() => (unwell(record) ? setFailure(record.id) : openTarget(record.id, row.open)))}
        />
      ))}
      <Dialog open={Boolean(failed)} onOpenChange={(open) => !open && setFailure(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{failed ? `${failed.name} Failed to Load` : "Failed to Load"}</DialogTitle>
            <DialogDescription>Its code did not load. The rest of kollab keeps working.</DialogDescription>
          </DialogHeader>
          {failed ? (
            <PluginFailure
              inset={false}
              error={failed.error ?? failed.entry.error ?? ""}
              onRetry={() => {
                retryPlugin(failed.id);
                setFailure(null);
              }}
            />
          ) : null}
        </DialogContent>
      </Dialog>
    </>
  );
}

function PageMessage({ children, onExit }: { children: ReactNode; onExit: () => void }) {
  return (
    <div role="status" className="flex flex-col items-start gap-3 px-4 py-6 sm:px-6">
      <p className="text-muted-foreground">{children}</p>
      <Button type="button" variant="outline" size="sm" className="pointer-coarse:min-h-11" onClick={onExit}>
        Back to Chat
      </Button>
    </div>
  );
}

/** A plugin's page: the whole main area with its own tab bar. */
export function PluginPage({ pluginId, pageId, onExit, session }: {
  pluginId: string; pageId: string; onExit: () => void;
  /** The chat behind the page, if one is open. */
  session?: { session_id: string; workspace?: string | null; name?: string; identity?: string };
}) {
  const snapshot = usePlugins();
  const titleRef = useRef<HTMLHeadingElement>(null);
  const record = snapshot.plugins.find((item) => item.id === pluginId);
  const page = record?.contributions.pages.find((item) => item.id === pageId);
  const name = record?.name ?? snapshot.names[pluginId] ?? "This plugin";
  const declared = (record?.entry.contributes.pages ?? []).find(
    (item) => typeof item === "object" && item !== null && item.id === pageId,
  );
  const title =
    page?.title ?? (typeof declared === "object" && typeof declared?.title === "string" ? declared.title : name);
  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true });
  }, [pluginId, pageId]);
  const { session_id, workspace, name: chatName, identity } = session ?? {};
  const pluginSession = useMemo(
    () => session_id ? { session_id, workspace: workspace ?? "", name: chatName, identity } : undefined,
    [session_id, workspace, chatName, identity],
  );

  let body: ReactNode;
  if (snapshot.off) body = <PageMessage onExit={onExit}>Plugins are off for this page.</PageMessage>;
  else if (!snapshot.listed || record?.status === "loading")
    body = (
      <p role="status" className="text-muted-foreground flex items-center gap-2 px-4 py-6 sm:px-6">
        <MetaballLoader size={16} aria-hidden="true" /> Loading…
      </p>
    );
  else if (!record) body = <PageMessage onExit={onExit}>{snapshot.listError ?? `${name} is off`}</PageMessage>;
  else if (record.status === "failed")
    body = <PluginFailure title={`${name} Failed to Load`} error={record.error ?? ""} onRetry={() => retryPlugin(record.id)} />;
  else if (!page) body = <PageMessage onExit={onExit}>{`${name} has no page to show here.`}</PageMessage>;
  else body = <PluginTabs record={record} tabs={page.tabs} session={pluginSession} rendererPrefix="page-tab" surfaceId={page.id} />;

  return (
    <main aria-label={title} className="bg-background flex h-full min-h-0 min-w-0 flex-col text-sm">
      <header className="flex shrink-0 items-center gap-3 px-4 py-3 sm:px-6">
        <SidebarTrigger className="-ml-1 lg:hidden" />
        <h1 ref={titleRef} tabIndex={-1} className="min-w-0 flex-1 truncate text-lg font-semibold outline-none">
          {title}
        </h1>
        <VoiceSetupRing />
        <TooltipIconButton tooltip={`Close ${title}`} className="size-8 pointer-coarse:size-11" onClick={onExit}>
          <CloseCircleFilled className="size-4" aria-hidden="true" />
        </TooltipIconButton>
      </header>
      {body}
    </main>
  );
}

function dismissNotice(pluginId: string, key: number) {
  pluginRegistry.contribute(pluginId, (current) => ({
    ...current,
    notices: current.notices.filter((item) => item.key !== key),
  }));
}

function pressNotice(record: PluginRecord, notice: PluginNotice) {
  const button = notice.button;
  if (!button) return;
  dismissNotice(record.id, notice.key);
  if (button.open) return openTarget(record.id, button.open);
  const fail = (error: unknown) => {
    if (!pluginRegistry.getSnapshot().plugins.some((current) => current.id === record.id && current.k === record.k)) return;
    logPluginFailure(record.id, "notice action failed", error);
    record.k?.toast(SAFE_PLUGIN_ACTION_ERROR);
  };
  try {
    void Promise.resolve(button.run?.()).catch(fail);
  } catch (error) {
    fail(error);
  }
}

/** Plugin notices: one line and at most one button each, above the chat like kollab's own. */
export function PluginNotices() {
  const { plugins } = usePlugins();
  const notices = plugins.flatMap((record) => record.contributions.notices.map((notice) => ({ record, notice })));
  if (!notices.length) return null;
  return (
    <>
      {notices.map(({ record, notice }) => (
        <NoticeBar
          key={`${record.id}:${notice.key}`}
          actions={
            notice.button ? (
              <NoticeAction onClick={() => pressNotice(record, notice)}>{notice.button.label}</NoticeAction>
            ) : undefined
          }
          onDismiss={() => dismissNotice(record.id, notice.key)}
        >
          {notice.text}
        </NoticeBar>
      ))}
    </>
  );
}

/** The open plugin modal: the plugin's tabs in the Settings dialog shape. */
export function PluginModalHost() {
  const { modal, plugins } = usePlugins();
  const record = modal ? plugins.find((item) => item.id === modal.plugin) : undefined;
  const spec = record?.contributions.modals.find((item) => item.id === modal?.modal);
  if (!record || !spec) return null;
  return (
    <Dialog open onOpenChange={(open) => !open && pluginRegistry.closeModal()}>
      <PanelDialogSurface>
        <DialogHeader className="shrink-0 px-4 pt-4 pb-2 sm:px-6">
          <DialogTitle>{spec.title}</DialogTitle>
          <DialogDescription className="sr-only">{record.name}</DialogDescription>
        </DialogHeader>
        <PluginTabs record={record} tabs={spec.tabs} rendererPrefix="modal-tab" surfaceId={spec.id} />
      </PanelDialogSurface>
    </Dialog>
  );
}

export type PluginViewTab = readonly [PluginViewKey, string, ComponentType<{ className?: string }>];

type CachedPluginViewIcon = {
  record: PluginRecord;
  viewId: string;
  icon: unknown;
  Component: ComponentType<{ className?: string }>;
};

const pluginViewIconCache = new Map<PluginViewKey, CachedPluginViewIcon>();

function PluginViewIcon({
  record,
  viewId,
  icon,
  className,
}: {
  record: PluginRecord;
  viewId: string;
  icon: unknown;
  className?: string;
}) {
  const Icon = pluginIcon(icon);
  if (typeof icon !== "function") return <Icon className={className} />;
  return (
    <PluginMount
      record={record}
      renderer={`view-icon:${viewId}`}
      resetKey={icon}
      inline
      errorFallback={<ComponentFilled className={className} aria-hidden="true" />}
    >
      <Icon className={className} />
    </PluginMount>
  );
}

/** The plugin tabs for the chat's view list; one that needs a folder hides for a chat with none. */
export function pluginViews(snapshot: PluginsSnapshot, hasFolder: boolean): PluginViewTab[] {
  const liveKeys = new Set<PluginViewKey>();
  const tabs: PluginViewTab[] = [];
  for (const record of snapshot.plugins) {
    if (record.status !== "ready") continue;
    for (const view of record.contributions.views) {
      const key = pluginViewKey(record.id, view.id);
      liveKeys.add(key);
      let cached = pluginViewIconCache.get(key);
      if (!cached) {
        const Component: ComponentType<{ className?: string }> = (props) => {
          const current = pluginViewIconCache.get(key);
          return current ? (
            <PluginViewIcon record={current.record} viewId={current.viewId} icon={current.icon} {...props} />
          ) : null;
        };
        cached = { record, viewId: view.id, icon: view.icon, Component };
        pluginViewIconCache.set(key, cached);
      } else {
        cached.record = record;
        cached.viewId = view.id;
        cached.icon = view.icon;
      }
      if (hasFolder || !view.needs_folder) tabs.push([key, view.label, cached.Component]);
    }
  }
  for (const key of pluginViewIconCache.keys()) {
    if (!liveKeys.has(key)) pluginViewIconCache.delete(key);
  }
  return tabs;
}

/** Whether a chat can show this plugin view now; a chat on a removed or unavailable one shows Chat. */
export function pluginViewAvailable(snapshot: PluginsSnapshot, key: string, hasFolder: boolean): boolean {
  const parsed = parsePluginViewKey(key);
  const record = parsed ? snapshot.plugins.find((item) => item.id === parsed.pluginId) : undefined;
  const view = record?.status === "ready" ? record.contributions.views.find((item) => item.id === parsed?.viewId) : undefined;
  return Boolean(view && (hasFolder || !view.needs_folder));
}

/**
 * Whether a chat's plugin tab is gone for good: its plugin is off, failed, or no longer adds that view. Such a
 * chat goes to Chat. A plugin still loading (an update) or a tab that needs a folder this chat lacks is not gone.
 */
export function pluginViewGone(snapshot: PluginsSnapshot, key: string): boolean {
  const parsed = parsePluginViewKey(key);
  if (!parsed) return false;
  const record = snapshot.plugins.find((item) => item.id === parsed.pluginId);
  if (record?.status === "loading") return false;
  return !record || record.status === "failed" || !record.contributions.views.some((item) => item.id === parsed.viewId);
}

/** A plugin view in the chat's main area; it receives the open chat's session and folder. */
export function PluginViewHost({
  viewKey,
  session,
  sendToCurrentAgent,
  workspaceApi,
}: {
  viewKey: string;
  workspaceApi?: Pick<import("@/api").EngineApi, "request">;
  sendToCurrentAgent?: (text: string) => Promise<void>;
  session: { session_id: string; workspace?: string | null; name?: string; identity?: string };
}) {
  const snapshot = usePlugins();
  const { session_id, workspace, name, identity } = session;
  const pluginSession = useMemo(
    () => ({ session_id, workspace: workspace ?? "", name, identity }),
    [session_id, workspace, name, identity],
  );
  const parsed = parsePluginViewKey(viewKey);
  const record = parsed ? snapshot.plugins.find((item) => item.id === parsed.pluginId) : undefined;
  const view = record?.contributions.views.find((item) => item.id === parsed?.viewId);
  if (!record?.k || !view) return null;
  return (
    <PluginMount record={record} renderer={`view:${view.id}`} resetKey={session_id}>
      <SessionBoundPluginView key={JSON.stringify([record.id, view.id, session_id, workspace])}
        record={record} View={view.render} session={pluginSession} send={sendToCurrentAgent} viewId={view.id} workspaceApi={workspaceApi} />
    </PluginMount>
  );
}

/** A chat view receives a host-owned, recipient-free callback. Old closures cannot send after unmount. */
function SessionBoundPluginView({ record, View, session, send, viewId, workspaceApi }: {
  viewId: string;
  workspaceApi?: Pick<import("@/api").EngineApi, "request">;
  record: PluginRecord;
  View: import("./sdk").PluginComponent;
  session: import("./sdk").PluginSession;
  send?: (text: string) => Promise<void>;
}) {
  const live = useRef(false);
  const pending = useRef(false);
  useLayoutEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const current = useRef({ record, send, session, workspaceApi });
  current.current = { record, send, session, workspaceApi };
  const reads = useRef(new Set<AbortController>());
  const hasWorkspaceGrant = (entry: PluginRecord["entry"], capability = "workspace:read") => Boolean(entry.enabled && !entry.shadowed &&
    entry.state === "ok" && entry.uses?.includes(capability) && entry.granted?.includes(capability));
  const workspaceReady = hasWorkspaceGrant(record.entry);
  const draftReady = hasWorkspaceGrant(record.entry, "workspace:draft");
  const draftOwner = useMemo(() => Symbol("selected draft view"), [record.k, workspaceApi, draftReady, session.session_id, session.workspace]);
  const currentDraftOwner = useRef(draftOwner);
  currentDraftOwner.current = draftOwner;
  useLayoutEffect(() => () => clearDraftOwner(draftOwner), [draftOwner]);
  const reportDraftDirty = useMemo(() => {
    if (!workspaceApi || !session.workspace || !draftReady) return undefined;
    const valid = () => {
      const latest = pluginRegistry.getSnapshot().plugins.find(item => item.id === record.id);
      return Boolean(live.current && currentDraftOwner.current === draftOwner && current.current.record.k === record.k &&
        current.current.session.session_id === session.session_id &&
        current.current.session.workspace === session.workspace &&
        current.current.workspaceApi && latest && latest.k === record.k &&
        latest.status === "ready" && hasWorkspaceGrant(latest.entry, "workspace:draft"));
    };
    return (dirty: boolean) => reportHostDraftDirty(draftOwner, dirty, valid);
  }, [workspaceApi, session.session_id, session.workspace, record.k, record.id, draftReady, draftOwner]);
  useLayoutEffect(() => () => {
    for (const read of reads.current) read.abort();
  }, [record.k, workspaceApi, workspaceReady, draftReady]);
  const workspaceAction = useMemo(() => {
    if (!workspaceApi || !session.workspace) return undefined;
    return async (path: string, options: { body?: unknown; signal?: AbortSignal } | undefined, capability: "workspace:read" | "workspace:draft") => {
      const check = () => {
        const latest = pluginRegistry.getSnapshot().plugins.find(item => item.id === record.id);
        if (!live.current || current.current.record.k !== record.k ||
            current.current.session.session_id !== session.session_id ||
            current.current.session.workspace !== session.workspace ||
            !current.current.workspaceApi || !latest || latest.k !== record.k || latest.status !== "ready" ||
            !hasWorkspaceGrant(latest.entry, capability)) throw new Error("This plugin workspace view is no longer available.");
      };
      check();
      if (typeof path !== "string" || !/^[a-zA-Z0-9_.-]+(?:\/[a-zA-Z0-9_.-]+)*(?:\?[^#]*)?$/.test(path) ||
          path.split("?")[0].split("/").some(part => part === "." || part === "..")) throw new Error("Invalid workspace read route.");
      const isDraft = capability === "workspace:draft";
      const mutating = ["draft/start", "draft/save", "draft/restore"].includes(path);
      if (isDraft && !["draft/base", "draft/open", "draft/revisions", "draft/start", "draft/save", "draft/restore"].includes(path)) throw new Error("Invalid draft operation.");
      if (isDraft && (!options?.body || typeof options.body !== "object" || Array.isArray(options.body))) throw new Error("Draft request body required.");
      let serialized = options?.body === undefined ? undefined : JSON.stringify(options.body);
      let hash: string | undefined;
      if (isDraft && serialized !== undefined) {
        const snapshot = JSON.parse(serialized);
        if (mutating) {
          if (typeof snapshot.chapterId !== "string" || !snapshot.chapterId) throw new Error("Draft chapter required.");
          if (!window.confirm(`${record.name}: ${path.split("/")[1]} a separate author draft for chapter ${snapshot.chapterId} in ${session.workspace}? The original manuscript is not changed.`)) return { cancelled: true };
          check();
          snapshot.confirmed = true;
          serialized = JSON.stringify(snapshot);
        }
        hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(serialized)))).map(byte => byte.toString(16).padStart(2,"0")).join("");
        check();
      }
      const method = serialized === undefined ? "GET" : "POST";
      const controller = new AbortController();
      reads.current.add(controller);
      const abort = () => controller.abort();
      options?.signal?.addEventListener("abort", abort, { once: true });
      const api = workspaceApi;
      const base = `/plugins/${record.id}`;
      let nonce: string | undefined;
      try {
        if (options?.signal?.aborted) abort();
        if (controller.signal.aborted) throw new Error("Workspace read cancelled.");
        // Mint with no caller abort: if the view closes before this returns,
        // the host can still revoke the returned capability in finally.
        const minted = await api.request(`${base}/workspace-view`, {
          method: "POST", body: JSON.stringify({ session_id: session.session_id, view_id: viewId, method, path, ...(isDraft ? {capability, body_sha256: hash} : {}) }),
        });
        const result = await minted.json() as { nonce?: unknown };
        if (typeof result.nonce !== "string" || !/^[a-zA-Z0-9_-]{32,128}$/.test(result.nonce)) throw new Error("Invalid workspace view authorization.");
        const issuedNonce = result.nonce;
        nonce = issuedNonce;
        check();
        if (controller.signal.aborted) throw new Error("Workspace read cancelled.");
        const response = await api.request(`${base}/api/${path}`, {
          method, ...(serialized !== undefined ? {body: serialized} : {}),
          headers: { "X-Kollab-Workspace-View": issuedNonce }, signal: controller.signal,
        }, false);
        const data = await response.json();
        check();
        if (controller.signal.aborted) throw new Error("Workspace read cancelled.");
        return data;
      } finally {
        // Both successful and abandoned requests lose the one-use authorization.
        if (nonce) void api.request(`${base}/workspace-view/${nonce}`, { method: "DELETE" }).catch(() => {});
        reads.current.delete(controller);
        options?.signal?.removeEventListener("abort", abort);
      }
    };
  }, [workspaceApi, session.session_id, session.workspace, record.k, record.id, workspaceReady, draftReady, viewId]);
  const workspaceRead = useMemo<WorkspaceRead | undefined>(() => workspaceReady && workspaceAction ? (path, options) => workspaceAction(path, options, "workspace:read") : undefined, [workspaceReady, workspaceAction]);
  const workspaceDraft = useMemo<WorkspaceDraft | undefined>(() => draftReady && workspaceAction ? (path, options) => workspaceAction(path, options, "workspace:draft") : undefined, [draftReady, workspaceAction]);
  const hasReviewGrant = (entry: PluginRecord["entry"]) => hasWorkspaceGrant(entry) &&
    ["workspace:review", "agents"].every(cap => entry.uses?.includes(cap) && entry.granted?.includes(cap));
  const reviewReady = hasReviewGrant(record.entry);
  const reviewBusy = useRef(false);
  const workspaceReview = useMemo<WorkspaceReview | undefined>(() => {
    if (!workspaceApi || !session.workspace || !reviewReady || !["manucraft", "manucraft@dev"].includes(record.id) || viewId !== "book-workspace") return undefined;
    return async (path, options) => {
      const check = () => {
        const latest = pluginRegistry.getSnapshot().plugins.find(item => item.id === record.id);
        if (!live.current || current.current.record.k !== record.k || current.current.session.session_id !== session.session_id || current.current.session.workspace !== session.workspace || !current.current.workspaceApi || !latest || latest.k !== record.k || latest.status !== "ready" || !hasReviewGrant(latest.entry)) throw new Error("This chapter review view is no longer authorized.");
      };
      check();
      if (!["review/start", "review/answer", "review/apply", "review/cancel"].includes(path) || !options?.body || reviewBusy.current) throw new Error("Invalid or pending chapter review action.");
      const body = JSON.stringify(options.body);
      const bytes = new TextEncoder().encode(body);
      if (bytes.length > 32000) throw new Error("Chapter review request is too large.");
      const detail = path === "review/start" ? "Sends only this chapter's text to the model you picked. It gets no tools and no other chapters. This may use model credits." : path === "review/answer" ? "Send this answer to the exact retained review session." : path === "review/apply" ? "Save the reviewed metadata only; the manuscript remains unchanged." : "Cancel this exact review session.";
      reviewBusy.current = true;
      const controller = new AbortController(); reads.current.add(controller);
      const abort = () => controller.abort(); options.signal?.addEventListener("abort", abort, { once: true });
      let nonce: string | undefined;
      const base = `/plugins/${record.id}`;
      try {
        if (options.signal?.aborted) abort();
        if (controller.signal.aborted) return null;
        if (!window.confirm(`${record.name} — ${session.name ?? session.identity ?? session.session_id} in ${session.workspace}\n\n${detail}\n\nExact action: ${path}\n${body}`)) return null;
        check();
        const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))).map(value => value.toString(16).padStart(2,"0")).join("");
        check();
        if (controller.signal.aborted) return null;
        const minted = await workspaceApi.request(`${base}/workspace-review`, {method:"POST",body:JSON.stringify({session_id:session.session_id,view_id:viewId,method:"POST",path,body_sha256:digest})});
        const result = await minted.json() as {nonce?: unknown};
        if (typeof result.nonce !== "string" || !/^[a-zA-Z0-9_-]{32,128}$/.test(result.nonce)) throw new Error("Invalid chapter review authorization.");
        nonce = result.nonce;
        check(); if (controller.signal.aborted) return null;
        const reply = await workspaceApi.request(`${base}/api/${path}`, {method:"POST",body,headers:{"X-Kollab-Workspace-View":nonce},signal:controller.signal},false);
        const data = await reply.json(); check(); if (controller.signal.aborted) throw new Error("Chapter review action interrupted; check status.");
        if (!reply.ok) throw new Error("Chapter review action refused; check status.");
        return data;
      } finally {
        if (nonce) void workspaceApi.request(`${base}/workspace-view/${nonce}`, {method:"DELETE"}).catch(()=>{});
        reads.current.delete(controller); options.signal?.removeEventListener("abort", abort); reviewBusy.current=false;
      }
    };
  }, [workspaceApi, session.session_id, session.workspace, record.k, record.id, reviewReady, viewId]);
  const granted = (entry: PluginRecord["entry"]) =>
    entry.enabled && !entry.shadowed && entry.state === "ok" &&
    entry.uses?.includes("agents:handoff") && entry.granted?.includes("agents:handoff");
  const handoffToAgent: AgentHandoff | undefined = send && session.workspace && granted(record.entry)
    ? async (text) => {
        const validate = () => {
          const latest = pluginRegistry.getSnapshot().plugins.find((item) => item.id === record.id);
          if (!live.current || current.current.record.k !== record.k ||
              current.current.session.session_id !== session.session_id ||
              current.current.session.workspace !== session.workspace ||
              !current.current.send || !latest || latest.k !== record.k || latest.status !== "ready" ||
              !granted(latest.entry)) throw new Error("This plugin handoff is no longer available.");
        };
        validate();
        if (typeof text !== "string" || !text.trim() || text.length > 4000) {
          throw new Error("Enter a message of 1 to 4000 characters.");
        }
        if (pending.current) throw new Error("A handoff is already pending.");
        pending.current = true;
        try {
          if (!window.confirm(`${record.name} asks to send this message to ${session.name ?? session.identity ?? session.session_id} in ${session.workspace}:\n\n${text}`)) return "cancelled";
          validate();
          await current.current.send!(text);
          return "sent";
        } finally { pending.current = false; }
      }
    : undefined;
  return <View k={record.k!} session={session} handoffToAgent={handoffToAgent} workspaceRead={workspaceRead} workspaceDraft={workspaceDraft} workspaceReview={workspaceReview} reportDraftDirty={reportDraftDirty} />;
}
