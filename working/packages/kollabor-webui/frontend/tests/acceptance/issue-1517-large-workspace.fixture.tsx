import { createRoot } from "react-dom/client";
import { FileTree } from "../../src/components/code/file-tree";
import "../../src/styles.css";

createRoot(document.getElementById("root")!).render(
  <main className="h-[680px] w-[420px] overflow-auto p-3">
    <FileTree
      sessionId="issue-1517-proof"
      workspace="/home/user"
      daemonNotice={{ notice: null, busy: false, onRestart: () => {} }}
    />
  </main>,
);
