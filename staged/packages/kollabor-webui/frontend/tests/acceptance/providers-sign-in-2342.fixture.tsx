import { createRoot } from "react-dom/client";
import type { EngineApi, Profile } from "../../src/api";
import { Providers } from "../../src/components/panels/Providers";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

// Harness rows with each sign-in state the engine can report (#2342). Fake API, no engine.
const profiles: Profile[] = [
  { name: "Claude Code", provider: "acp", acp_command: ["claude-agent-acp"], sign_in_status: "signed_in" },
  { name: "Codex", provider: "acp", acp_command: ["codex-acp"], sign_in_status: "not_signed_in" },
  { name: "Research harness with a very long provider name", provider: "acp", acp_command: ["research-acp"], sign_in_status: "not_signed_in" },
  { name: "Gemini", provider: "acp", acp_command: ["gemini"] },
  { name: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", api_key_set: true },
];
const jobs = { default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } };
const api = {
  listProfiles: async () => ({ profiles, providers: [] }),
  listLoadouts: async () => ({ loadouts: [], count: 0 }),
  listModelChoices: async () => ({ choices: [] }),
  getJobs: async () => structuredClone(jobs),
  putJobs: async () => jobs,
  testProfile: async () => ({ success: true, message: "Connected" }),
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <TooltipProvider>
    <main className="bg-background text-foreground flex min-h-screen flex-col gap-4 py-4">
      <h1 className="px-4 text-lg font-semibold sm:px-6">Settings</h1>
      <Providers api={api} />
    </main>
  </TooltipProvider>,
);
