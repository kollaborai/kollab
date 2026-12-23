import { createRoot } from "react-dom/client";
import { EditorPane } from "../../src/components/code/editor-pane";
import { GitPanel } from "../../src/components/code/git/git-panel";
import { useEditorStore } from "../../src/components/code/editor-store";
import { setCodeRoot, setCodeSession } from "../../src/lib/code-fetch";
import "../../src/styles.css";

const pane = useEditorStore.getState().activePaneId;
const daemonNotice = { notice: null, fallbackName: "agent", busy: false, onRestart: () => {} };
setCodeSession("fixture");
setCodeRoot("/fixture");
useEditorStore.getState().openFile(pane, "/fixture/.diffs/abcd.diff", "abcd.diff", ".diff", "real file");
useEditorStore.getState().pinFile("/fixture/.diffs/abcd.diff");
createRoot(document.getElementById("root")!).render(
  <div style={{ display: "flex", width: "100vw", height: "100vh" }}>
    <div style={{ flex: "0 0 240px", minWidth: 0 }}><GitPanel sessionId="fixture" workspace="/fixture" daemonNotice={daemonNotice} onOpenFile={() => {}} onOpenDiff={() => {}} /></div>
    <div style={{ flex: 1 }}><EditorPane paneId={pane} rootPath="/fixture" /></div>
  </div>,
);
