import { useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi, Session } from "../src/api";
import { SessionPanel } from "../src/components/shell/SessionPanel";
import "../src/styles.css";

const api = {
  getSessionMcp: async () => ({ servers: {} }),
  listMcpServers: async () => ({ servers: {} }),
  listHubAgents: async () => ({ agents: [] }),
} as unknown as EngineApi;

function Fixture() {
  const [workspace, setWorkspace] = useState<string | null>(null);
  const session = {
    session_id: "remote-agent@remote-device",
    name: "Remote agent session",
    agent: "coder",
    identity: "remote-agent",
    profile: "default",
    workspace,
    device: "remote-device",
    external: true,
  } as Session;

  return (
    <main className="flex min-h-screen w-full items-start justify-center bg-background p-4 text-foreground">
      <div className="w-full max-w-sm">
        <button type="button" onClick={() => setWorkspace("remote-project-fixture")}>
          Report remote workspace
        </button>
        <SessionPanel
          api={api}
          session={session}
          profiles={[]}
          pool={[]}
          onStatus={() => {}}
          onSessionUpdated={() => {}}
          onOpenSettings={() => {}}
          onHistoryCleared={async () => {}}
          view="chat"
          onViewChange={() => {}}
          sheetOpen
          onSheetOpenChange={() => {}}
        />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Fixture />);
