import { useState } from "react";
import { createRoot } from "react-dom/client";
import { GitPanel } from "../../src/components/code/git/git-panel";
import "../../src/styles.css";

function Fixture() {
  const [active, setActive] = useState(true);
  const daemonNotice = { notice: null, fallbackName: "agent", busy: false, onRestart: () => {} };
  return (
    <main className="flex h-screen flex-col gap-3 bg-background p-6 text-foreground">
      <div className="flex gap-3">
        <button type="button" onClick={() => setActive(false)}>Return to Chat</button>
        <button type="button" onClick={() => setActive(true)}>Open Git</button>
      </div>
      <p role="status">{active ? "Git view" : "Chat view"}</p>
      <div className="min-h-0 flex-1" style={{ display: active ? "flex" : "none" }}>
        <GitPanel
          sessionId="fixture"
          workspace="/fixture"
          active={active}
          daemonNotice={daemonNotice}
          onOpenFile={() => {}}
          onOpenDiff={() => {}}
        />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Fixture />);
