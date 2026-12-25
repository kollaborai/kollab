import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type EngineApi } from "@/api";

type Authorization = { sessionId: string; server: string; attempt: string; url: string; scopes: string[] };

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

  useEffect(() => {
    if (authorization && authorization.sessionId !== sessionId) {
      void api.cancelMcpAuthorization(authorization.sessionId, authorization.server, authorization.attempt).catch(() => undefined);
      setAuthorization(null);
    }
  }, [api, authorization, sessionId]);

  useEffect(() => {
    generation.current += 1;
    return () => {
      generation.current += 1;
      const attempt = pending.current;
      if (attempt) void api.cancelMcpAuthorization(attempt.sessionId, attempt.server, attempt.attempt).catch(() => undefined);
    };
  }, [api]);

  useEffect(() => {
    if (!active || !authorization || authorization.sessionId !== sessionId) return;
    let current = true;
    let running = false;
    const check = async () => {
      if (!current || running || document.visibilityState === "hidden") return;
      running = true;
      try {
        const result = await api.mcpAuthorizationStatus(authorization.sessionId, authorization.server, authorization.attempt);
        if (!current || activeSession.current !== authorization.sessionId || result.status === "pending") return;
        setAuthorization(null);
        if (result.status === "connected") await callbacks.current.onConnected(authorization.sessionId);
        else if (result.status === "disconnected") callbacks.current.onError("Server disconnected after sign-in.");
        else callbacks.current.onError(`Sign-in for ${authorization.server} was not completed.`);
      } catch {
        if (current) callbacks.current.onError("MCP sign-in status is unavailable. Try again.");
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
    if (activeSession.current !== id || started !== generation.current) {
      await api.cancelMcpAuthorization(id, server, auth.attempt_id);
      return;
    }
    let validUrl = false;
    let scopes: string[] = [];
    try {
      const url = new URL(auth.authorization_url);
      validUrl = !url.username && !url.password && (url.protocol === "https:" || (url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)));
      const scopeParameters = url.searchParams.getAll("scope");
      const requested = scopeParameters.length === 1 ? scopeParameters[0] : "";
      if (requested.length <= 160 && /^[\x20-\x7e]*$/.test(requested)) {
        const values = requested.split(/\s+/).filter(Boolean);
        if (values.length <= 8) scopes = values;
      }
    } catch { /* Reject malformed authorization URLs. */ }
    if (!validUrl) {
      await api.cancelMcpAuthorization(id, server, auth.attempt_id);
      throw new Error("Invalid sign-in address");
    }
    setAuthorization({ sessionId: id, server, attempt: auth.attempt_id, url: auth.authorization_url, scopes });
    window.open(auth.authorization_url, "_blank", "noopener,noreferrer");
  }, [api]);

  const cancel = useCallback(async () => {
    if (!authorization) return;
    try {
      await api.cancelMcpAuthorization(authorization.sessionId, authorization.server, authorization.attempt);
      if (activeSession.current === authorization.sessionId) {
        setAuthorization(null);
        callbacks.current.onError("Sign-in was cancelled.");
      }
    } catch {
      if (activeSession.current === authorization.sessionId) callbacks.current.onError("Sign-in could not be cancelled.");
    }
  }, [api, authorization]);

  const errorMessage = (error: unknown, fallback: string) => error instanceof ApiError && error.status === 403
    ? "Start this sign-in on the computer running the agent."
    : fallback;

  return { authorization: authorization?.sessionId === sessionId ? authorization : null, begin, cancel, errorMessage };
}
