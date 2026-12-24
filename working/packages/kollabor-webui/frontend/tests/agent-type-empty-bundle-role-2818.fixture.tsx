import { createRoot } from "react-dom/client";
import type { EngineApi } from "../src/api";
import { AgentTypeAssignment } from "../src/components/panels/AgentTypeAssignment";
import "../src/styles.css";

const api = {
  listAgentTypes: async () => ({ types: [], count: 0 }),
  getAgentDefinition: async () => ({
    name: "koordinator",
    system_prompt: "",
    description: null,
    tools: null,
    skills: [],
    layer: "bundled" as const,
    type: null,
  }),
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <main className="bg-background text-foreground mx-auto min-h-screen max-w-5xl p-8">
    <h1 className="text-lg font-semibold">Agent Settings</h1>
    <h2 className="mt-6 text-sm font-semibold">Agent Type</h2>
    <AgentTypeAssignment api={api} agent="koordinator" workspace="/fixture/workspace" />
  </main>,
);
