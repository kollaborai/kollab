import { createRoot } from "react-dom/client";
import type { EngineApi, Session } from "../src/api";
import { SessionPanel } from "../src/components/shell/SessionPanel";
import "../src/styles.css";

const api = {
  getSessionMcp: async () => ({ servers: { memory: { status: "offline", tools: [], tool_count: 0 } } }),
  listMcpServers: async () => ({ servers: { memory: { command: "missing-memory-server" } } }),
  connectMcp: async () => ({ status: "enabled", reason: "Executable not found" }),
  getSessionContext: async () => ({ used: 0, window: 0, status: "idle" }),
} as unknown as EngineApi;
const session = { session_id: "proof", name: "Chat", identity: "coder", workspace: "/workspace" } as Session;

createRoot(document.getElementById("root")!).render(
  <main className="flex min-h-screen w-full items-start justify-center bg-background p-4 text-foreground">
    <div className="w-full max-w-sm">
      <SessionPanel api={api} session={session} profiles={[]} pool={[]} onStatus={() => {}}
        onSessionUpdated={() => {}} onOpenSettings={() => {}} view="chat" onViewChange={() => {}}
        sheetOpen onSheetOpenChange={() => {}} />
    </div>
  </main>,
);
