import { createRoot } from "react-dom/client";
import { FileTree } from "../../src/components/code/file-tree";
import { setCodeRoot, setCodeSession } from "../../src/lib/code-fetch";
import "../../src/styles.css";

setCodeSession("file-tree-root-first-proof");
setCodeRoot("/home/user/project");

createRoot(document.getElementById("root")!).render(
  <main className="h-[680px] w-[420px] overflow-auto p-3">
    <FileTree
      sessionId="file-tree-root-first-proof"
      workspace="/home/user/project"
      daemonNotice={{ notice: null, busy: false, onRestart: () => {} }}
    />
  </main>,
);
