import { createRoot } from "react-dom/client";
import type { EngineApi } from "../src/api";
import { AgentTypeAssignment } from "../src/components/panels/AgentTypeAssignment";
import "../src/styles.css";

const types = Array.from({ length: 26 }, (_, i) => ({ slug: `type-${i}`, name: `Type ${i + 1}`, agents: i + 1 }));
const api = {
  listAgentTypes: async () => ({ types, count: types.length }),
  getAgentDefinition: async () => ({ name: "coder", type: "type-0", type_missing: false }),
  getAgentType: async (slug: string) => ({ ...types.find((item) => item.slug === slug), description: "A shared agent type", version: 1, updated_at: "", section_order: [], enabled_sections: [], tools: [], skills: [], sections: [] }),
  listTools: async () => ({ tools: [] }), listSkills: async () => ({ skills: [] }),
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <main className="bg-background text-foreground flex h-screen flex-col p-4">
    <h1 className="text-lg font-semibold">Agent Settings · Agent Type</h1>
    <AgentTypeAssignment api={api} agent="coder" workspace="/fixture" />
  </main>,
);
