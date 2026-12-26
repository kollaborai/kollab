import { createRoot } from "react-dom/client";

import "../src/styles.css";
import { TerminalView } from "../src/components/terminal/TerminalView";

const daemonNotice = { notice: null, busy: false, onRestart: () => {} };

createRoot(document.getElementById("root")!).render(
  <main
    className="dark"
    data-testid="terminal-proof-screen"
    style={{ display: "flex", height: "100vh", minHeight: 0, width: "100vw" }}
  >
    <TerminalView
      sessionId="terminal-browser-proof-session"
      workspace="/proof/workspace"
      daemonNotice={daemonNotice}
    />
  </main>,
);
