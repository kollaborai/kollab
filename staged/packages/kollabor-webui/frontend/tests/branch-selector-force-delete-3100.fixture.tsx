import { createRoot } from "react-dom/client";

import "../src/styles.css";
import { BranchSelector } from "../src/components/code/git/branch-selector";

const scenario = new URLSearchParams(window.location.search).get("scenario") ?? "filled";
const root = document.getElementById("root");
if (!root) throw new Error("Branch selector proof root is missing.");

createRoot(root).render(
  <main className="min-h-screen bg-background p-4 text-foreground">
    <h1 className="mb-3 text-sm font-semibold">Git branches</h1>
    <BranchSelector
      sessionId="branch-selector-force-delete-3100"
      workspace={`/proof/${scenario}`}
    />
  </main>,
);
