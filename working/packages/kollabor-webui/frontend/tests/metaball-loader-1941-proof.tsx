import { createElement } from "react";
import { createRoot } from "react-dom/client";
import { MetaballLoader } from "../src/components/ui/metaball-loader";
import "../src/styles.css";

const root = createRoot(document.getElementById("root")!);
root.render(
  createElement(
    "main",
    { className: "bg-background text-foreground flex min-h-screen flex-col items-center justify-center gap-8 p-8" },
    createElement("h1", { className: "text-lg font-medium" }, "Loading your workspace"),
    createElement("section", { className: "flex items-center gap-8", "aria-label": "Loading indicators" },
      createElement("div", { className: "flex flex-col items-center gap-2" },
        createElement(MetaballLoader, { size: 56, label: "Loading workspace" }),
        createElement("span", { className: "text-muted-foreground text-xs" }, "Full view · 56 px")),
      createElement("div", { className: "flex flex-col items-center gap-2" },
        createElement(MetaballLoader, { size: 16, label: "Loading files" }),
        createElement("span", { className: "text-muted-foreground text-xs" }, "Inline · 16 px"))),
  ),
);
