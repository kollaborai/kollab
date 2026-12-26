import { useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, type EngineApi, type Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import type { SettingsTab } from "../src/components/panels/panel-model";
import "../src/styles.css";

const session: Session = { session_id: "mcp-fixture", identity: "Fixture Agent", agent: "fixture", workspace: "/fixture" };
const api = {
  listMcpServers: async () => ({ servers: { documentation: { type: "http", url: "https://example.com/mcp", enabled: true }, local: { type: "stdio", command: "sample-server", enabled: false } } }),
  listAgentTypes: async () => ({ types: [], count: 0 }),
  loadConfig: async () => ({}),
  updateMcpServer: async () => {
    if (new URLSearchParams(window.location.search).get("ownership") === "1") {
      throw new ApiError("fixture only", 503, { detail: "MCP credential ownership changed" });
    }
    return { ok: true };
  },
} as unknown as EngineApi;
function Fixture() {
  const [tab, setTab] = useState<SettingsTab>("mcp");
  return <PanelHost api={api} session={session} profiles={[]} open onOpenChange={() => {}} tab={tab} onTabChange={setTab} intent={null} onChanged={() => {}} onSessionUpdated={() => {}} mode="app" />;
}
createRoot(document.getElementById("root")!).render(<Fixture />);
