import { createRoot } from "react-dom/client";
import { SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { PluginPage } from "@/plugins/surfaces";
import { createPluginLoader } from "@/plugins/loader";
import { pluginRegistry } from "@/plugins/registry";
import type { PluginEntry } from "@/plugins/sdk";
import "@/styles.css";

declare global {
  interface Window {
    __kollabBuiltinPluginEntry?: PluginEntry;
  }
}

async function mountBuiltInPluginScreen() {
  const entry = window.__kollabBuiltinPluginEntry;
  if (!entry) throw new Error("The staged built-in plugin entry is missing.");

  const loader = createPluginLoader(pluginRegistry, {
    list: async () => ({ schema: 1, server_time: Math.floor(Date.now() / 1000), plugins: [entry] }),
    importModule: (url) => import(/* @vite-ignore */ `${url}&module=1`),
    async fetchText(url, options) {
      const response = await fetch(url, { signal: options?.signal });
      if (!response.ok) throw new Error(`Could not read staged plugin asset: HTTP ${response.status}.`);
      return response.text();
    },
    addStyle(id, href) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = href;
      link.dataset.pluginStyle = id;
      document.head.append(link);
      return () => link.remove();
    },
    api: {
      request: async () => new Response("{}", { headers: { "content-type": "application/json" } }),
      stream: async () => {},
    },
  });

  await loader.refresh();
  await loader.idle();
  const record = pluginRegistry.getSnapshot().plugins.find((plugin) => plugin.id === entry.id);
  if (record?.status !== "ready") {
    throw new Error(`The staged built-in plugin did not load: ${record?.error ?? "no plugin record"}.`);
  }

  const root = document.getElementById("root");
  if (!root) throw new Error("The built-in plugin screen root is missing.");
  createRoot(root).render(
    <SidebarProvider>
      <TooltipProvider>
        <div className="h-full w-full min-w-0">
          <PluginPage pluginId={entry.id} pageId="hello-page" onExit={() => {}} />
        </div>
      </TooltipProvider>
    </SidebarProvider>,
  );
}

void mountBuiltInPluginScreen().catch((error: unknown) => {
  console.error(error);
  document.documentElement.dataset.proofError = error instanceof Error ? error.message : String(error);
});
