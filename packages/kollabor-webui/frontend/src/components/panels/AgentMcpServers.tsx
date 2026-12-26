import { useCallback, useEffect, useRef, useState } from "react";
import { type EngineApi, type McpServer, type McpServerConfig } from "@/api";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Button } from "@/components/ui/button";
import { useMcpAuthorization } from "@/components/panels/useMcpAuthorization";
import { McpPrimitiveBrowser } from "@/components/panels/McpPrimitiveBrowser";
import { MCP_OWNERSHIP_CHANGED_MESSAGE } from "@/components/panels/mcpSettingsErrors";

type McpState =
  | { sessionId: string; status: "sessionless" | "loading" | "empty" | "error" }
  | { sessionId: string; status: "ready"; servers: Record<string, McpServer>; definitions: Record<string, McpServerConfig> };

const START = "Start a chat to see its MCP servers.";
const EMPTY = "No MCP servers are listed for this chat.";
const UNAVAILABLE = "MCP server status is unavailable.";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readServers(reply: unknown): Record<string, McpServer> | null {
  if (!isRecord(reply) || !isRecord(reply.servers)) return null;
  for (const server of Object.values(reply.servers)) {
    if (!isRecord(server) || (server.status !== "connected" && server.status !== "disconnected")) return null;
    if (server.status === "connected" && !Number.isInteger(server.tool_count)) return null;
  }
  return reply.servers as Record<string, McpServer>;
}

export function AgentMcpServers({ api, definitionApi = api, sessionId, device = "", readOnly = false, onManage }: { api: EngineApi; definitionApi?: EngineApi; sessionId: string; device?: string; readOnly?: boolean; onManage?: () => void }) {
  const [state, setState] = useState<McpState>(() => ({ sessionId, status: sessionId ? "loading" : "sessionless" }));
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [errorServer, setErrorServer] = useState<{ name: string; code: string | undefined } | null>(null);
  const request = useRef(0);
  const activeSession = useRef(sessionId);
  activeSession.current = sessionId;
  const load = useCallback(async (id: string, showLoading = true) => {
    const serial = ++request.current;
    if (!id) { setState({ sessionId: id, status: "sessionless" }); return; }
    if (showLoading) setState({ sessionId: id, status: "loading" });
    try {
      const [reply, definitionsReply] = await Promise.all([api.getSessionMcp(id), definitionApi.listMcpServers()]);
      if (serial !== request.current || activeSession.current !== id) return;
      const servers = readServers(reply);
      const definitions = definitionsReply.servers;
      if (!servers || !isRecord(definitions)) { setState({ sessionId: id, status: "error" }); return; }
      setState(Object.keys(servers).length || Object.keys(definitions).length
        ? { sessionId: id, status: "ready", servers, definitions }
        : { sessionId: id, status: "empty" });
    } catch {
      if (serial === request.current && activeSession.current === id) setState({ sessionId: id, status: "error" });
    }
  }, [api, definitionApi]);
  useEffect(() => {
    setError("");
    setErrorServer(null);
    setBusy(null);
    void load(sessionId);
    return () => { request.current += 1; };
  }, [load, sessionId]);

  const auth = useMcpAuthorization(api, sessionId, async (id) => {
    setError("");
    setErrorServer(null);
    await load(id, false);
  }, setError);

  useEffect(() => {
    if (!sessionId || busy || auth.authorization) return;
    let running = false;
    let cancelled = false;
    const refresh = async () => {
      if (running || cancelled || document.visibilityState === "hidden") return;
      running = true;
      try { await load(sessionId, false); }
      finally { running = false; }
    };
    const timer = window.setInterval(() => void refresh(), 3000);
    const onVisibility = () => { if (document.visibilityState !== "hidden") void refresh(); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [auth.authorization, busy, load, sessionId]);

  const toggle = async (name: string, connected: boolean) => {
    const id = sessionId;
    const previousErrorCode = state.sessionId === id && state.status === "ready" ? state.servers[name]?.error_code : undefined;
    let resultErrorCode: string | undefined;
    request.current += 1;
    setBusy(name); setError(""); setErrorServer(null);
    try {
      if (connected) await api.disconnectMcp(id, name);
      else {
        const result = await api.connectMcp(id, name);
        resultErrorCode = result.error_code;
        if (result.status === "auth_required") {
          await auth.begin(name, id);
          return;
        }
        if (result.status !== "connected") throw new Error("Connection failed");
      }
      if (activeSession.current === id) await load(id, false);
    } catch (reason) {
      if (activeSession.current === id) {
        setErrorServer({ name, code: previousErrorCode });
        setError(auth.errorMessage(reason, resultErrorCode === "connection_guard_changed"
          ? MCP_OWNERSHIP_CHANGED_MESSAGE : `Could not ${connected ? "disconnect" : "connect"} ${name}.`));
        await load(id, false);
      }
    } finally { if (activeSession.current === id) setBusy(null); }
  };

  const status = state.sessionId === sessionId ? state.status : sessionId ? "loading" : "sessionless";
  const ready = state.sessionId === sessionId && state.status === "ready" ? state : null;
  const names = ready ? Array.from(new Set([...Object.keys(ready.definitions), ...Object.keys(ready.servers)])) : [];
  return <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 py-4 text-sm sm:px-6">
    {onManage ? <Button type="button" size="sm" variant="outline" className="self-start" onClick={onManage}>Manage Servers</Button> : null}
    {error ? <p role="alert" className="text-destructive">{error}</p> : null}
    {auth.authorization ? <div role="status" className="flex flex-wrap items-center gap-2">
      <span>Waiting for sign-in to {auth.authorization.server}.</span>
      {auth.authorization.scopes.length ? <span className="break-all">Requested access: {auth.authorization.scopes.join(", ")}.</span> : <span>Review requested access on the sign-in page.</span>}
      <a href={auth.authorization.url} target="_blank" rel="noreferrer" className="underline">Open Sign-In Page</a>
      <Button type="button" size="sm" variant="outline" onClick={() => void auth.cancel()}>Cancel</Button>
    </div> : null}
    {status === "sessionless" ? <p className="text-muted-foreground">{START}</p>
      : status === "loading" ? <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} label="Loading MCP servers" /></div>
        : status === "empty" ? <p className="text-muted-foreground">{EMPTY}</p>
          : status === "error" ? <p role="alert" className="text-destructive">{UNAVAILABLE}</p>
            : ready ? <div className="min-h-0 overflow-y-auto rounded-lg bg-foreground/[0.035]">
              {names.map((name) => {
                const server = ready.servers[name];
                const connected = server?.status === "connected";
                const stopFailed = server?.error_code === "server_stop_failed";
                const signingIn = auth.authorization?.server === name;
                const actionFailed = Boolean(error && errorServer?.name === name && errorServer.code === server?.error_code);
                const showOwnershipStatus = server?.error_code === "connection_guard_changed"
                  && error !== MCP_OWNERSHIP_CHANGED_MESSAGE;
                const manageable = Boolean(server || ready.definitions[name]);
                const available = Array.isArray(server?.capabilities) ? server.capabilities.filter((item) => item === "resources" || item === "prompts") : [];
                const tools = Array.isArray(server?.tool_details) ? server.tool_details.filter((tool) => isRecord(tool) && typeof tool.name === "string" && typeof tool.display_name === "string") : [];
                return <div key={name} className="flex items-start justify-between gap-4 px-3 py-2.5">
                  <div className="min-w-0 flex-1"><div className="break-words">{name}</div><div className="text-muted-foreground">{signingIn ? "Signing in…" : stopFailed ? "Stop Failed" : connected ? `Connected · ${server.tool_count} ${server.tool_count === 1 ? "Tool" : "Tools"}` : "Not Connected"}</div>
                    {!signingIn && (!actionFailed || showOwnershipStatus) ? <>
                    {server?.error_code === "tool_identity_collision" ? <p role="alert" className="text-destructive">The server returned conflicting tool identities. Contact its owner before retrying.</p> : null}
                    {server?.error_code === "identity_check_unavailable" ? <p role="alert" className="text-destructive">Kollab could not check tool identities. Restart the agent and retry.</p> : null}
                    {server?.error_code === "secure_url_query_unavailable" ? <p role="alert" className="text-destructive">The saved server URL is locked. Unlock credential storage or re-enter the URL in Manage Servers.</p> : null}
                    {server?.error_code === "registration_unavailable" ? <p role="alert" className="text-destructive">The saved client registration is unavailable. Unlock credential storage or configure it again in Manage Servers.</p> : null}
                    {server?.error_code === "connection_guard_busy" ? <p role="alert" className="text-destructive">Another MCP setup is in progress. Try again.</p> : null}
                    {server?.error_code === "connection_guard_unavailable" ? <p role="alert" className="text-destructive">Kollab could not access local connection storage. Check permissions and try again.</p> : null}
                    {server?.error_code === "connection_guard_changed" ? <p role="alert" className="text-destructive">{MCP_OWNERSHIP_CHANGED_MESSAGE}</p> : null}
                    {server?.error_code === "server_stop_failed" ? <p role="alert" className="text-destructive">The server did not stop. Retry disconnecting.</p> : null}
                    {server?.error_code === "change_notifications_unavailable" ? <p role="alert" className="text-destructive">Kollab could not monitor tool changes. Reconnect or contact the server owner.</p> : null}
                    {server?.error_code === "tool_refresh_failed" ? <p role="alert" className="text-destructive">Could not refresh the server&apos;s tools. Reconnect and try again.</p> : null}
                    {server?.error_code === "scope_revoke_pending" ? <p role="alert" className="text-destructive">Tool changes are waiting for permission cleanup. Disconnect and reconnect to retry.</p> : null}
                    {server?.error_code === "change_notifications_recovering" ? <p role="status" className="text-muted-foreground">Reconnecting to tool updates…</p> : null}
                    </> : null}
                    {connected && server?.content_notifications_available === false ? <p role="status" className="text-muted-foreground">Server content updates are unavailable. Refresh lists before using them.</p> : null}
                    {connected && server?.resource_notifications_available === false ? <p role="status" className="text-muted-foreground">Resource updates are unavailable. Read the resource again before using it.</p> : null}
                    {connected && available.length && !readOnly ? <McpPrimitiveBrowser key={JSON.stringify([device, sessionId, name])} api={api} sessionId={sessionId} device={device} server={name} capabilities={available} contentRevision={server?.content_revision} /> : null}
                    {connected && tools.length ? <details className="mt-1"><summary className="cursor-pointer text-muted-foreground">View available tools</summary><ul className="mt-1 max-h-40 list-inside list-disc overflow-y-auto break-words text-muted-foreground">{tools.map((tool) => <li key={tool.name}>{tool.display_name}</li>)}</ul></details> : null}
                  </div>
                  {!readOnly && manageable ? <Button type="button" size="sm" variant="outline" disabled={busy !== null || auth.authorization !== null} onClick={() => void toggle(name, connected || stopFailed)}>{stopFailed ? "Retry Disconnect" : connected ? "Disconnect" : "Connect"}</Button> : null}
                </div>;
              })}
            </div> : null}
  </div>;
}

export function AgentPlugins() {
  return <div className="flex flex-1 px-4 py-5 text-sm text-muted-foreground sm:px-6">Agents share their plugins. Choose them in Settings &gt; Plugins.</div>;
}
