import { createRoot } from "react-dom/client";
import type { EngineApi, Session } from "../src/api";
import { SessionPanel } from "../src/components/shell/SessionPanel";
import "../src/styles.css";

const api = {
  getSessionMcp: async () => ({ servers: {} }),
  listMcpServers: async () => ({ servers: {} }),
} as unknown as EngineApi;

const session = {
  session_id: "fixture-session",
  name: "Fixture Session",
  identity: "fixture-agent",
  workspace: "/fixture",
  approval_mode: "default",
} as Session;

createRoot(document.getElementById("root")!).render(
  <main className="flex min-h-screen w-full items-start justify-center bg-background p-4 text-foreground">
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
      sheetOpen={false}
      onSheetOpenChange={() => {}}
    />
  </main>,
);
