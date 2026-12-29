import { useCallback, useRef } from "react";
import type { AgentSettingsApi } from "@/api";

export function messageOf(error: unknown) {
  if (error && typeof error === "object" && "body" in error) {
    const body = (error as { body?: { detail?: unknown; error?: { detail?: unknown; message?: unknown } } }).body;
    const detail = body?.detail ?? body?.error?.detail ?? body?.error?.message;
    if (typeof detail === "string") return detail;
  }
  return error instanceof Error ? error.message : String(error);
}

/** Serialize full definition saves and recover from a failed write when no newer write is queued. */
export function useAgentDefinitionSaveQueue({
  api,
  agent,
  workspace,
  target,
  targetRef,
  generationRef,
  read,
  setError,
}: {
  api: AgentSettingsApi;
  agent: string;
  workspace: string;
  target: string;
  targetRef: React.MutableRefObject<string>;
  generationRef: React.MutableRefObject<number>;
  read: (agent: string, workspace: string, generation: number) => Promise<void>;
  setError: (error: string | null) => void;
}) {
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const pendingRef = useRef(0);

  return useCallback((field: "skills" | "tools", values: string[]) => {
    const clickedTarget = target;
    const clickedAgent = agent;
    const clickedWorkspace = workspace;
    const generation = generationRef.current;
    pendingRef.current += 1;
    const save = async () => {
      try {
        await api.updateAgentDefinition(clickedAgent, { [field]: values, scope: "project", workspace: clickedWorkspace });
      } catch (reason) {
        if (pendingRef.current === 1) await read(clickedAgent, clickedWorkspace, generation);
        if (targetRef.current === clickedTarget && generationRef.current === generation) setError(messageOf(reason));
      } finally {
        pendingRef.current -= 1;
      }
    };
    queueRef.current = queueRef.current.then(save, save);
  }, [agent, api, generationRef, read, setError, target, targetRef, workspace]);
}
