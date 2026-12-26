import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type EngineApi } from "@/api";
import { MCP_OWNERSHIP_CHANGED_MESSAGE } from "@/components/panels/mcpSettingsErrors";

type Authorization = { sessionId: string; server: string; attempt: string; url: string; scopes: string[]; remote: boolean };

/** One sign-in flow shared by the agent settings and session controls. */
export function useMcpAuthorization(
  api: EngineApi,
  sessionId: string,
  onConnected: (sessionId: string) => Promise<void>,
  onError: (message: string) => void,
  active = true,
) {
  const [authorization, setAuthorization] = useState<Authorization | null>(null);
  const activeSession = useRef(sessionId);
  const pending = useRef<Authorization | null>(null);
  const generation = useRef(0);
  const callbacks = useRef({ onConnected, onError });
  activeSession.current = sessionId;
  pending.current = authorization;
  callbacks.current = { onConnected, onError };

  const cancelAttempt = useCallback((id: string, server: string, attempt: string, remote: boolean) => remote
    ? api.cancelRemoteMcpAuthorization(id, server, attempt)
    : api.cancelMcpAuthorization(id, server, attempt), [api]);

  useEffect(() => {
    if (authorization && authorization.sessionId !== sessionId) {
      void cancelAttempt(authorization.sessionId, authorization.server, authorization.attempt, authorization.remote).catch(() => undefined);
      setAuthorization(null);
    }
  }, [cancelAttempt, authorization, sessionId]);

  useEffect(() => {
    generation.current += 1;
    return () => {
      generation.current += 1;
      const attempt = pending.current;
      if (attempt) void cancelAttempt(attempt.sessionId, attempt.server, attempt.attempt, attempt.remote).catch(() => undefined);
    };
  }, [cancelAttempt]);

  useEffect(() => {
    if (!active || !authorization || authorization.sessionId !== sessionId) return;
    let current = true;
    let running = false;
    const check = async () => {
      if (!current || running || document.visibilityState === "hidden") return;
      running = true;
      try {
        const result = authorization.remote
          ? await api.mcpRemoteAuthorizationStatus(authorization.sessionId, authorization.server, authorization.attempt)
          : await api.mcpAuthorizationStatus(authorization.sessionId, authorization.server, authorization.attempt);
        if (!current || activeSession.current !== authorization.sessionId || result.status === "pending") return;
        setAuthorization(null);
        if (result.status === "connected") await callbacks.current.onConnected(authorization.sessionId);
        else if (result.status === "connection_guard_changed") callbacks.current.onError(MCP_OWNERSHIP_CHANGED_MESSAGE);
        else if (result.status === "disconnected") callbacks.current.onError("Server disconnected after sign-in.");
        else callbacks.current.onError(`Sign-in for ${authorization.server} was not completed.`);
      } catch (error) {
        if (current && authorization.remote && error instanceof ApiError && error.status === 409) {
          setAuthorization(null);
          callbacks.current.onError(`Sign-in for ${authorization.server} is no longer pending. Try again.`);
        } else if (current) callbacks.current.onError("MCP sign-in status is unavailable. Try again.");
      } finally { running = false; }
    };
    const timer = window.setInterval(() => void check(), 2000);
    const onVisibility = () => { if (document.visibilityState !== "hidden") void check(); };
    document.addEventListener("visibilitychange", onVisibility);
    void check();
    return () => { current = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisibility); };
  }, [active, api, authorization, sessionId]);

  const begin = useCallback(async (server: string, id: string) => {
    if (id !== activeSession.current) return;
    const started = generation.current;
    const auth = await api.beginMcpAuthorization(id, server);
    if (auth.status === "connected") {
      if (id === activeSession.current && started === generation.current) await callbacks.current.onConnected(id);
      return;
    }
    if (!auth.attempt_id || !auth.authorization_url) throw new Error("Sign-in unavailable");
    const remote = auth.transport === "remote";
    if (activeSession.current !== id || started !== generation.current) {
      await cancelAttempt(id, server, auth.attempt_id, remote);
      return;
    }
    let validUrl = false;
    let scopes: string[] = [];
    try {
      const url = new URL(auth.authorization_url);
      validUrl = !url.username && !url.password && (url.protocol === "https:" || (!remote && url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)));
      const scopeParameters = url.searchParams.getAll("scope");
      const requested = scopeParameters.length === 1 ? scopeParameters[0] : "";
      if (requested.length <= 160 && /^[\x20-\x7e]*$/.test(requested)) {
        const values = requested.split(/\s+/).filter(Boolean);
        if (values.length <= 8) scopes = values;
      }
    } catch { /* Reject malformed authorization URLs. */ }
    if (!validUrl) {
      await cancelAttempt(id, server, auth.attempt_id, remote);
      throw new Error("Invalid sign-in address");
    }
    setAuthorization({ sessionId: id, server, attempt: auth.attempt_id, url: auth.authorization_url, scopes, remote });
    window.open(auth.authorization_url, "_blank", "noopener,noreferrer");
  }, [api, cancelAttempt]);

  const cancel = useCallback(async () => {
    if (!authorization) return;
    try {
      await cancelAttempt(authorization.sessionId, authorization.server, authorization.attempt, authorization.remote);
      if (activeSession.current === authorization.sessionId) {
        setAuthorization(null);
        callbacks.current.onError("Sign-in was cancelled.");
      }
    } catch {
      if (activeSession.current === authorization.sessionId) callbacks.current.onError("Sign-in could not be cancelled.");
    }
  }, [cancelAttempt, authorization]);

  const errorMessage = (error: unknown, fallback: string) => {
    if (error instanceof ApiError && error.status === 403) return "Start this sign-in on the computer running the agent.";
    if (error instanceof ApiError && error.status === 409 && error.body && typeof error.body === "object") {
      const detail = (error.body as { detail?: unknown }).detail;
      if (detail && typeof detail === "object" && (detail as { code?: unknown }).code === "mcp_ownership_changed") {
        return MCP_OWNERSHIP_CHANGED_MESSAGE;
      }
      if (detail && typeof detail === "object" && (detail as { code?: unknown }).code === "mcp_callback_mismatch") {
        return "The agent could not confirm its sign-in address. Restart the agent and try again.";
      }
      if (detail && typeof detail === "object" && (detail as { code?: unknown }).code === "mcp_stop_unconfirmed") {
        return "The agent could not confirm that the server stopped. Restart the agent and try again.";
      }
    }
    return fallback;
  };

  return { authorization: authorization?.sessionId === sessionId ? authorization : null, begin, cancel, errorMessage };
}
