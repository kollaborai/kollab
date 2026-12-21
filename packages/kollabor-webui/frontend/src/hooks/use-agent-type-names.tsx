import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { EngineApi } from "@/api";

export const AgentTypeNamesContext = createContext<Readonly<Record<string, string>>>({});
export const agentTypeName = (names: Readonly<Record<string, string>>, slug?: string | null) => slug ? names[slug] || "" : "";
export const useAgentTypeNames = () => useContext(AgentTypeNamesContext);

/** All agent surfaces share the engine client's cached list of agent type names. */
export function AgentTypeNamesProvider({ api, children }: { api: EngineApi; children: ReactNode }) {
  const [names, setNames] = useState<Readonly<Record<string, string>>>({});
  useEffect(() => {
    let active = true;
    void api.listAgentTypeNames().then((result) => { if (active) setNames(result); }).catch(() => {});
    return () => { active = false; };
  }, [api]);
  return <AgentTypeNamesContext.Provider value={names}>{children}</AgentTypeNamesContext.Provider>;
}
