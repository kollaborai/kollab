import { useState } from "react";
import { createRoot } from "react-dom/client";

import type { EngineApi, Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import type { AgentSettingsTab } from "../src/components/panels/AgentSettings";
import "../src/styles.css";

const session: Session = {
  session_id: "agent-settings-mcp-fixture",
  identity: "Fixture Agent",
  agent: "fixture-agent",
  workspace: "/fixture/workspace",
};

const fixtureApi = {
  listMcpServers: async () => ({ servers: {} }),
  getSessionMcp: async (sessionId: string) => {
    if (sessionId !== session.session_id) throw new Error("unexpected fixture session");
    return {
      session_id: sessionId,
      servers: {
        "workspace-files": {
          status: "connected",
          tool_count: 3,
          tools: [{ name: "read_file" }, { name: "write_file" }, { name: "list_files" }],
        },
        "local-index": {
          status: "disconnected",
          error: "fixture process details stay private",
          error_code: "connection_guard_unavailable",
        },
      },
    };
  },
  listAgentTypes: async () => ({ types: [], count: 0 }),
  loadConfig: async () => ({}),
} as unknown as EngineApi;

function AgentSettingsMcpFixture() {
  const [agentTab, setAgentTab] = useState<AgentSettingsTab>("mcp-servers");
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

createRoot(document.getElementById("root")!).render(<AgentSettingsMcpFixture />);
