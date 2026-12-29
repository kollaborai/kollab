import { createRoot } from "react-dom/client";

import { TerminalViewer } from "../src/components/terminal/terminal-viewer";
import { useTerminalWsConnection } from "../src/components/terminal/use-terminal-ws-connection";

function TerminalMuxProof() {
  const connection = useTerminalWsConnection({
    sessionId: "terminal-browser-proof-session",
    workspace: "/proof/workspace",
  });

  return (
    <main
      style={{
        display: "flex",
        height: "100vh",
        minHeight: 0,
        width: "100vw",
        background: "#1a1a1a",
        color: "#e5e5e5",
      }}
    >
      <div
        data-terminal-view=""
        data-status={connection.status}
        style={{
          position: "relative",
          flex: 1,
          minHeight: 0,
          overflow: "hidden",
          padding: 8,
        }}
      >
        <TerminalViewer connection={connection} />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<TerminalMuxProof />);
