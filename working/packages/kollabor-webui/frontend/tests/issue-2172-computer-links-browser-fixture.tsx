import { createRoot } from "react-dom/client";
import { defaultComponents } from "../src/components/assistant-ui/markdown-text";
import "../src/styles.css";

const Link = defaultComponents.a!;
createRoot(document.getElementById("root")!).render(
  <main className="min-h-screen bg-background p-6 text-foreground">
    <p>Here is the local development page:</p>
    <Link href="http://localhost:3000/">http://localhost:3000/</Link>
  </main>,
);
