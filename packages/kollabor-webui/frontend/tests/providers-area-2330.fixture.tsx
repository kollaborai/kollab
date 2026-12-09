import { createRoot } from "react-dom/client";

import type { EngineApi, Jobs, Loadout, ModelChoice, Profile } from "../src/api";
import { Providers } from "../src/components/panels/Providers";
import { TooltipProvider } from "../src/components/ui/tooltip";
import "../src/styles.css";

const profiles: Profile[] = [
  { name: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", api_key_set: true },
  { name: "OpenAI API", provider: "openai", model: "gpt-5.1", api_key_set: true },
  { name: "Local Models", provider: "openai-compatible", model: "qwen3-32b", base_url: "http://localhost:1234/v1" },
];

const loadouts: Loadout[] = [
  { name: "Sonnet High", provider_profile: "Anthropic API", model: "claude-sonnet-5-5", effort: "high" },
  { name: "GPT Balanced", provider_profile: "OpenAI API", model: "gpt-5.1", effort: "medium" },
  { name: "Local Medium", provider_profile: "Local Models", model: "qwen3-32b", effort: "medium" },
];

const jobs: Jobs = {
  default: { use: "Sonnet High", fallback: "Local Medium" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};

const choices: ModelChoice[] = [
  { profile: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", effort: "high" },
  { profile: "OpenAI API", provider: "openai", model: "gpt-5.1", effort: "medium" },
  { profile: "Local Models", provider: "openai-compatible", model: "qwen3-32b", effort: "medium" },
];

const fixtureApi = {
  listProfiles: async () => ({ profiles, providers: [] }),
  listLoadouts: async () => ({ loadouts, count: loadouts.length }),
  getJobs: async () => jobs,
  listModelChoices: async () => ({ choices }),
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <TooltipProvider><Providers api={fixtureApi} /></TooltipProvider>,
);
