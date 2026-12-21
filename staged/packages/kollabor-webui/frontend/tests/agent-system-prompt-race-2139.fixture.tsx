import { useState } from "react";
import { createRoot } from "react-dom/client";

import type { AgentDefinition, AgentType, EngineApi, Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import type { AgentSettingsTab } from "../src/components/panels/AgentSettings";
import "../src/styles.css";

declare global {
  interface Window {
    __systemPromptRace: {
      requestedAgents: string[];
      switchActiveAgentToBeta: () => void;
      resolveAlphaDefinition: () => void;
    };
  }
}

const race = {
  requestedAgents: [] as string[],
  switchActiveAgentToBeta: () => {},
  resolveAlphaDefinition: () => {},
};
window.__systemPromptRace = race;

function definition(name: string, type: string): AgentDefinition {
  return {
    name,
    system_prompt: `Role prompt for ${name}`,
    description: null,
    tools: null,
    skills: [],
    layer: "project",
    type,
    sections: null,
    effective_sections: [],
    type_missing: false,
  };
}

function agentType(slug: string): AgentType {
  const agentName = slug === "alpha-type" ? "alpha" : "beta";
  return {
    slug,
    name: `${agentName} type`,
    description: "",
    version: 1,
    updated_at: "2026-01-01T00:00:00Z",
    section_order: ["shared-guidance"],
    enabled_sections: ["shared-guidance"],
    tools: ["*"],
    skills: [],
    sections: [{
      id: "shared-guidance",
      title: "Shared guidance",
      text: `${agentName} shared guidance`,
      provider_variants: [],
    }],
  };
}

let resolveAlpha!: (value: AgentDefinition) => void;
const alphaDefinition = new Promise<AgentDefinition>((resolve) => { resolveAlpha = resolve; });
race.resolveAlphaDefinition = () => resolveAlpha(definition("alpha", "alpha-type"));

const fixtureApi = {
  getAgentDefinition: async (name: string, workspace: string) => {
    if (workspace !== "/fixture/workspace") throw new Error(`unexpected workspace ${workspace}`);
    race.requestedAgents.push(name);
    if (name === "alpha") return alphaDefinition;
    if (name === "beta") return definition("beta", "beta-type");
    throw new Error(`unexpected agent ${name}`);
  },
  getAgentType: async (slug: string, workspace: string) => {
    if (workspace !== "/fixture/workspace") throw new Error(`unexpected workspace ${workspace}`);
    return agentType(slug);
  },
} as unknown as EngineApi;

function AgentSystemPromptRaceFixture() {
  const [activeAgent, setActiveAgent] = useState("alpha");
  const [agentTab, setAgentTab] = useState<AgentSettingsTab>("system-prompt");
  race.switchActiveAgentToBeta = () => setActiveAgent("beta");
  const session: Session = {
    session_id: "agent-settings-system-prompt-race-fixture",
    identity: activeAgent,
    agent: activeAgent,
    workspace: "/fixture/workspace",
  };

  return (
    <PanelHost
      api={fixtureApi}
      session={session}
      profiles={[]}
      open
      onOpenChange={() => {}}
      tab="session"
      onTabChange={() => {}}
      intent={null}
      onChanged={() => {}}
      onSessionUpdated={() => {}}
      mode="agent"
      agentTab={agentTab}
      onAgentTabChange={setAgentTab}
    />
  );
}

createRoot(document.getElementById("root")!).render(<AgentSystemPromptRaceFixture />);
