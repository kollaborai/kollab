import { createRoot } from "react-dom/client";
import { TooltipProvider } from "../src/components/ui/tooltip";
import type { EngineApi } from "../src/api";
import { PluginsSettings } from "../src/plugins/settings";
import { pluginRegistry } from "../src/plugins/registry";
import type { PluginEntry } from "../src/plugins/sdk";
import { setPluginSettingsProofInventory } from "./plugin-settings-3060-stubs";
import "../src/styles.css";

type ProofState = "empty" | "selected";

declare global {
  interface Window {
    setPluginSettingsProofState: (state: ProofState) => Promise<void>;
  }
}

const emptyOmitted = {
  services: 0,
  uses: 0,
  granted: 0,
  settings: 0,
  setting_options: 0,
  option_labels: 0,
  contributions: 0,
};
const emptyContributions = { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] };
const builtIns: PluginEntry[] = [
  {
    id: "deep-thought",
    name: "Deep Thought",
    kind: "built-in",
    description: "Asks several reasoning passes in parallel before the main model answers.",
    surface: "both",
    enabled: true,
    shadowed: false,
    state: "ok",
    error: null,
    web: null,
    contributes: emptyContributions,
    services: [],
    settings: [],
    omitted: emptyOmitted,
  },
  {
    id: "example-plugin",
    name: "Example Plugin",
    kind: "built-in",
    enabled: false,
    shadowed: false,
    state: "off",
    error: null,
    web: null,
    contributes: emptyContributions,
    services: [],
    settings: [],
    omitted: emptyOmitted,
  },
];

let entries: PluginEntry[] = [];
const root = createRoot(document.getElementById("root")!);

async function renderProofState(state: ProofState): Promise<void> {
  entries = state === "empty" ? [] : builtIns;
  pluginRegistry.reset();
  pluginRegistry.setListed(null);
  setPluginSettingsProofInventory(entries);
  root.render(
    <TooltipProvider key={state}>
      <main className="flex h-screen min-h-0 flex-col bg-background text-foreground">
        <header className="shrink-0 px-6 py-4">
          <h1 className="text-base font-semibold">Settings</h1>
          <p className="text-muted-foreground text-sm">Plugins</p>
        </header>
        <div className="flex min-h-0 flex-1 flex-col">
          <PluginsSettings api={{ json: async (path: string) => {
        const enabled = path.includes("/enable");
        entries = entries.map((entry) => entry.id === "deep-thought" ? { ...entry, enabled, state: enabled ? "ok" : "off" } : entry);
        setPluginSettingsProofInventory(entries);
        return {};
      } } as EngineApi} />
        </div>
      </main>
    </TooltipProvider>,
  );
}

window.setPluginSettingsProofState = renderProofState;
history.replaceState({}, "", "/relay/v1/phone");
void renderProofState("selected");
