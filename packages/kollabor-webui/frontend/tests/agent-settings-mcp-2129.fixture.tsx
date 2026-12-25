import { useState } from "react";
import { createRoot } from "react-dom/client";

import { ApiError, type EngineApi, type Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import type { AgentSettingsTab } from "../src/components/panels/AgentSettings";
import "../src/styles.css";

const session: Session = {
  session_id: "agent-settings-mcp-fixture",
  identity: "Fixture Agent",
  agent: "fixture-agent",
  workspace: "/fixture/workspace",
};

const counters = globalThis as typeof globalThis & {
  __remoteMcpPolls: number; __remoteMcpCancels: number; __callbackMismatch: boolean;
};
counters.__remoteMcpPolls = 0;
counters.__remoteMcpCancels = 0;
counters.__callbackMismatch = false;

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
  connectMcp: async () => ({ status: "auth_required" }),
  beginMcpAuthorization: async () => {
    if (counters.__callbackMismatch) {
      throw new ApiError("conflict", 409, { detail: { code: "mcp_callback_mismatch" } });
    }
    return {
      status: "authorization_required", transport: "remote", attempt_id: "fixture-attempt",
      authorization_url: "https://auth.example/authorize?scope=read",
    };
  },
  mcpRemoteAuthorizationStatus: async () => { counters.__remoteMcpPolls += 1; return { status: "pending" }; },
  cancelRemoteMcpAuthorization: async () => { counters.__remoteMcpCancels += 1; return { status: "cancelled" }; },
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
