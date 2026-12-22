import { createRoot } from "react-dom/client";
import type { EngineApi, HistoryPage, HistoryPageOptions } from "../src/api";
import { TrajectoryView } from "../src/components/trajectory/TrajectoryView";
import "../src/styles.css";

const history: HistoryPage = {
  history: [{ role: "user", content: `Phone detail ${"x".repeat(500)}`, timestamp: "2026-12-01T00:00:00Z" }],
  start_index: 0,
  end_index: 1,
  has_more_older: false,
  older_cursor: null,
  has_more_newer: false,
  newer_cursor: null,
};
const api = {
  getHistoryPage: async (_sessionId: string, _options?: HistoryPageOptions) => history,
} as unknown as EngineApi;

const root = document.getElementById("root");
if (!root) throw new Error("Trajectory phone proof root is missing.");
createRoot(root).render(
  <main className="flex h-screen min-h-0 w-full flex-col bg-background text-foreground">
    <header className="shrink-0 px-4 py-3"><h1 className="text-sm font-semibold">Records</h1></header>
    <div className="flex min-h-0 w-full flex-1"><TrajectoryView api={api} sessionId="phone-proof" /></div>
  </main>,
);
