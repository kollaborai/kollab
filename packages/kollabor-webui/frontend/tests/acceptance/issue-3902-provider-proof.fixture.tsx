import { createRoot } from "react-dom/client";
import type { EngineApi, Jobs, Profile } from "../../src/api";
import { Providers } from "../../src/components/panels/Providers";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

declare global {
  interface Window {
    providerProofCalls: number;
    providerProofUpdates: unknown[];
    deferProviderProofCatalog: boolean;
    providerProofCatalogStarted: boolean;
    providerProofCatalogFinished: boolean;
    resolveProviderProofCheck?: (result: { success: boolean; message: string }) => void;
    resolveProviderProofCatalog?: () => void;
  }
}

const profile: Profile = {
  name: "Disposable Browser Harness",
  provider: "acp",
  model: "",
  acp_command: ["••••••••"],
  acp_adapter: "Safe OpenCode Adapter",
  env_keys: ["DISPOSABLE_TOKEN_NAME_ONLY"],
  description: "Synthetic browser fixture; no engine or key is used.",
};
const jobs: Jobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};

window.providerProofCalls = 0;
window.providerProofUpdates = [];
window.deferProviderProofCatalog = false;
window.providerProofCatalogStarted = false;
window.providerProofCatalogFinished = false;

const api = {
  listProfiles: async () => ({ profiles: [profile] }),
  listLoadouts: async () => ({ loadouts: [] }),
  getJobs: async () => structuredClone(jobs),
  listModelChoices: async () => {
    if (window.deferProviderProofCatalog) {
      window.deferProviderProofCatalog = false;
      window.providerProofCatalogStarted = true;
      await new Promise<void>((resolve) => { window.resolveProviderProofCatalog = resolve; });
      window.providerProofCatalogFinished = true;
    }
    return { choices: [] };
  },
  testProfile: async () => {
    window.providerProofCalls += 1;
    window.deferProviderProofCatalog = true;
    return await new Promise<{ success: boolean; message: string }>((resolve) => {
      window.resolveProviderProofCheck = resolve;
    });
  },
  updateProfile: async (_name: string, update: unknown) => {
    window.providerProofUpdates.push(update);
    return profile;
  },
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <TooltipProvider><Providers api={api} /></TooltipProvider>,
);
