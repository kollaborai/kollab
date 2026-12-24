import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi, HistoryPage, HistoryPageOptions } from "../src/api";
import { TrajectoryView } from "../src/components/trajectory/TrajectoryView";
import "../src/styles.css";

type HistoryCall = {
  sessionId: string;
  limit?: number;
  before: string | null;
  toolOutput?: "preview" | "full";
  hasSignal: boolean;
};

type TrajectoryProof = {
  initial: HistoryPage;
  earlier: HistoryPage;
  refreshed: HistoryPage;
  calls: HistoryCall[];
  turnCompletions: number;
  streamCalls: number;
};

declare global {
  interface Window {
    __trajectory2054Proof: TrajectoryProof;
  }
}

const proof = window.__trajectory2054Proof;
const api = {
  getHistoryPage: async (sessionId: string, options: HistoryPageOptions = {}) => {
    proof.calls.push({
      sessionId,
      limit: options.limit,
      before: options.before ?? null,
      toolOutput: options.toolOutput,
      hasSignal: Boolean(options.signal),
    });
    if (options.before) return proof.earlier;
    return proof.turnCompletions > 0 ? proof.refreshed : proof.initial;
  },
  streamEvents: async () => {
    proof.streamCalls += 1;
    return () => undefined;
  },
} as unknown as EngineApi;

function TrajectoryProofFixture() {
  const [refreshSignal, setRefreshSignal] = useState(3);

  useEffect(() => {
    const onTurnComplete = () => {
      proof.turnCompletions += 1;
      setRefreshSignal((signal) => signal + 1);
    };
    window.addEventListener("turn_complete", onTurnComplete);
    return () => window.removeEventListener("turn_complete", onTurnComplete);
  }, []);

  return (
    <main className="flex h-screen min-h-0 flex-col bg-background text-foreground">
      <header className="shrink-0 border-b px-4 py-3">
        <h1 className="text-sm font-semibold">Records</h1>
        <p className="text-muted-foreground mt-1 text-xs">Browser proof session</p>
      </header>
      <div className="flex min-h-0 flex-1">
        <TrajectoryView api={api} sessionId="trajectory-proof-session" refreshSignal={refreshSignal} />
      </div>
    </main>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Trajectory proof root element is missing.");
createRoot(root).render(<TrajectoryProofFixture />);
