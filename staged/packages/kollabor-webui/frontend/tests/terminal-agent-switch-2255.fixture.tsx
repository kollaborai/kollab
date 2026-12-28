import { useState } from "react";
import { createRoot } from "react-dom/client";

import "../src/styles.css";
import { TerminalView } from "../src/components/terminal/TerminalView";

const daemonNotice = { notice: null, busy: false, onRestart: () => {} };

function TerminalAgentSwitchProof() {
  const [agent, setAgent] = useState("agent-a");

  return (
    <main
      className="dark flex h-screen min-h-0 flex-col bg-background text-foreground"
      data-agent={agent}
    >
      <nav className="flex shrink-0 gap-2 p-2" aria-label="Proof agents">
        <button type="button" aria-pressed={agent === "agent-a"} onClick={() => setAgent("agent-a")}>
          Agent A
        </button>
        <button type="button" aria-pressed={agent === "agent-b"} onClick={() => setAgent("agent-b")}>
          Agent B
        </button>
      </nav>
      <div className="flex min-h-0 flex-1">
        <TerminalView
          key={`${agent}:proof-device:/proof/workspace`}
          sessionId={agent}
          device="proof-device"
          workspace="/proof/workspace"
          daemonNotice={daemonNotice}
        />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<TerminalAgentSwitchProof />);
