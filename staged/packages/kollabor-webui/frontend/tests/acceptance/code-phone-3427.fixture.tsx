// The real Code and Git pages over a made-up folder; ?mode=git shows the Git page. The answers live in the page itself,
// so it also opens in Safari on an iPhone or iPad.
import { createRoot } from "react-dom/client";
import { CodeEditorView } from "../../src/components/code/CodeEditorView";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

const folder = "/shared";
const answers: Record<string, unknown> = {
  folders: { default: folder, folders: [{ path: folder, branch: "main" }] },
  "fs/tree": { path: folder, tree: [{ name: "notes.md", path: `${folder}/notes.md`, type: "file", ext: "md" }, { name: "app.ts", path: `${folder}/app.ts`, type: "file", ext: "ts" }] },
  "fs/git-status": { status: { "app.ts": "M" } },
  "fs/file": { content: Array.from({ length: 60 }, (_, line) => `export const line${line} = "a line of the file, long enough to reach the edge";`).join("\n"), version: "1" },
  status: { branch: "main", upstream: null, ahead: 0, behind: 0, files: [{ path: "app.ts", name: "app.ts", staged: false, unstaged: true, untracked: false, statusCode: " M" }] },
  list_branches: { current: "main", branches: [{ name: "main", isCurrent: true, isRemote: false }] },
  log: { entries: [] },
};
const ask = window.fetch.bind(window);
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : String(input), location.href);
  if (url.pathname === "/api/config") return Response.json({ engine_url: location.origin });
  const [, route] = url.pathname.split("/code/");
  if (!url.pathname.startsWith("/sessions/") || !route) return ask(input, init);
  const name = route === "git" ? JSON.parse(String(init?.body)).action : route;
  return Response.json({ success: true, data: answers[name] ?? {} });
};

const mode = new URLSearchParams(location.search).get("mode") === "git" ? "git" : "code";
createRoot(document.getElementById("root")!).render(
  <TooltipProvider>
    <div style={{ display: "flex", height: "100dvh" }}>
      <CodeEditorView sessionId="fixture" workspace={folder} mode={mode}
        daemonNotice={{ notice: null, fallbackName: "agent", busy: false, onRestart: () => {} }} />
    </div>
  </TooltipProvider>,
);
