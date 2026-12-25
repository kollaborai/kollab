import { createRoot } from "react-dom/client";
import type { EngineApi, Profile } from "../../src/api";
import { AddProviderDialog } from "../../src/components/panels/AddProviderDialog";
import { Providers } from "../../src/components/panels/Providers";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

// Model switches in Add Provider and in a Provider's details (#2343). Fake API, no engine.
// ?view=providers shows Settings > Providers; the default is Add Provider.
const models = ["qwen3-32b", "qwen3-coder-30b", "qwen2.5-1.5b-instruct", "llama-4-scout", "nomic-embed-text"];
let profile: Profile = {
  name: "Local Models", provider: "custom", model: "qwen3-32b",
  base_url: "http://localhost:1234/v1", hidden_models: ["llama-4-scout", "nomic-embed-text"],
};
const seen = window as unknown as { created?: Record<string, unknown>; saved?: Record<string, unknown> };
const jobs = { default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } };
const none = async () => ({});
const api = {
  checkProvider: async () => ({ success: true, message: "Endpoint is reachable.", models }),
  createProfile: async (body: Record<string, unknown>) => { seen.created = body; return body; },
  updateProfile: async (_name: string, body: Record<string, unknown>) => { seen.saved = body; profile = { ...profile, ...body }; return profile; },
  testProfile: async () => ({ success: true, message: "Connected" }),
  deleteProfile: none,
  listProfiles: async () => ({ profiles: [profile], providers: [] }),
  listModelChoices: async () => ({ choices: models
    .filter((model) => model === profile.model || !profile.hidden_models?.includes(model))
    .map((model) => ({ profile: "Local Models", provider: "custom", model, effort: "" })) }),
  listLoadouts: async () => ({ loadouts: [], count: 0 }),
  createLoadout: none,
  getJobs: async () => structuredClone(jobs),
  putJobs: async () => structuredClone(jobs),
  panelAction: none,
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <TooltipProvider>
    {new URLSearchParams(location.search).get("view") === "providers"
      ? <Providers api={api} />
      : <AddProviderDialog api={api} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />}
  </TooltipProvider>,
);
