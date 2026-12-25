import { useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi, McpServerConfig, Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import type { SettingsTab } from "../src/components/panels/panel-model";
import "../src/styles.css";

const session: Session = { session_id: "mcp-fixture", identity: "Fixture Agent", agent: "fixture", workspace: "/fixture" };
const servers: Record<string, McpServerConfig> = {};
const api = {
  listMcpServers: async () => ({ servers: { ...servers } }),
  createMcpServer: async ({ name, ...definition }: McpServerConfig & { name: string }) => { servers[name] = { ...definition, connection_revision: "a".repeat(64) }; },
  updateMcpServer: async (name: string, definition: McpServerConfig) => { servers[name] = { ...servers[name], ...definition }; },
  setMcpClientRegistration: async (name: string) => { servers[name] = { ...servers[name], has_client_registration: true, connection_revision: "b".repeat(64) }; },
  listAgentTypes: async () => ({ types: [], count: 0 }),
  loadConfig: async () => ({}),
} as unknown as EngineApi;
function Fixture() {
  const [tab, setTab] = useState<SettingsTab>("mcp");
  return <PanelHost api={api} session={session} profiles={[]} open onOpenChange={() => {}} tab={tab} onTabChange={setTab} intent={null} onChanged={() => {}} onSessionUpdated={() => {}} mode="app" />;
}
createRoot(document.getElementById("root")!).render(<Fixture />);
