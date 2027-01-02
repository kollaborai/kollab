import { createRoot } from "react-dom/client";
import type { EngineApi } from "../src/api";
import { Providers } from "../src/components/panels/Providers";
import { TooltipProvider } from "../src/components/ui/tooltip";
import "../src/styles.css";

let finish: ((value: unknown) => void) | undefined;
Object.assign(window, { failInstall: () => finish?.({ success: false, error: "node_install_failed", message: "No internet connection is available to install Node.js." }) });
const api = {
  listProfiles: async () => ({ profiles: [{ name: "Claude Code", provider: "acp", model: "", acp_command: ["claude-agent-acp"] }], providers: [] }),
  listModelChoices: async () => ({ choices: [] }),
  listLoadouts: async () => ({ loadouts: [], count: 0 }),
  getJobs: async () => ({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
  testProfile: async () => ({ success: false, error: "adapter_not_found", message: "Adapter not found", installable: "claude-code" }),
  installAcpAdapter: () => new Promise((resolve) => { finish = resolve; }),
} as unknown as EngineApi;
createRoot(document.getElementById("root")!).render(<TooltipProvider><Providers api={api} /></TooltipProvider>);
