import { createRoot } from "react-dom/client";

import type { EngineApi, Jobs, Loadout, ModelChoice, Profile } from "../src/api";
import { Providers } from "../src/components/panels/Providers";
import { TooltipProvider } from "../src/components/ui/tooltip";
import "../src/styles.css";

type FixtureState = "populated" | "empty" | "long" | "chatgpt" | "opencode";

type OpenCodeInstallProof = {
  readonly checks: number;
  readonly installs: number;
  finishInstall: () => void;
};

declare global {
  interface Window {
    setProvidersProofState: (state: FixtureState) => void;
    openCodeInstallProof: OpenCodeInstallProof;
  }
}

let openCodeChecks = 0;
let openCodeInstalls = 0;
let finishOpenCodeInstall: (() => void) | undefined;

window.openCodeInstallProof = {
  get checks() { return openCodeChecks; },
  get installs() { return openCodeInstalls; },
  finishInstall: () => finishOpenCodeInstall?.(),
};

function fixtureApi(state: FixtureState): EngineApi {
  const empty = state === "empty" || state === "opencode";
  const long = state === "long";
  const chatgpt = state === "chatgpt";
  const anthropicProfileName = long
    ? "Anthropic API — Regional Research Cluster With Extended Deployment Name"
    : "Anthropic API";
  const sonnetProfileName = long
    ? "Sonnet High — Primary Profile for Production and Batch Inference"
    : "Sonnet High";
  const sonnetModelName = long
    ? "claude-sonnet-5-5-regional-research-extended-context"
    : "claude-sonnet-5-5";

  const profiles: Profile[] = empty ? [] : [
    { name: anthropicProfileName, provider: "anthropic", model: sonnetModelName, api_key_set: true },
    { name: "OpenAI API", provider: "openai", model: "gpt-5.1", api_key_set: true },
    ...(chatgpt ? [{ name: "openai-oauth", provider: "openai_responses", model: "gpt-6-luna" }] : []),
    { name: "Local Models", provider: "openai-compatible", model: "qwen3-32b", base_url: "http://localhost:1234/v1" },
  ];
  const loadouts: Loadout[] = empty ? [] : [
    { name: sonnetProfileName, provider_profile: anthropicProfileName, model: sonnetModelName, effort: "high" },
    { name: "GPT Balanced", provider_profile: "OpenAI API", model: "gpt-5.1", effort: "medium" },
    ...(chatgpt ? [{ name: "GPT Fast", provider_profile: "openai-oauth", model: "gpt-6-luna" }] : []),
    { name: "Local Medium", provider_profile: "Local Models", model: "qwen3-32b", effort: "medium" },
  ];
  const jobs: Jobs = {
    default: { use: empty ? "" : sonnetProfileName, fallback: empty ? "" : "Local Medium" },
    voice: { use: "", fallback: "" },
    utility: { use: "", fallback: "" },
  };
  const choices: ModelChoice[] = [
    { profile: anthropicProfileName, provider: "anthropic", model: sonnetModelName, effort: "high" },
    { profile: "OpenAI API", provider: "openai", model: "gpt-5.1", effort: "medium" },
    ...(chatgpt ? [{ profile: "openai-oauth", provider: "openai_responses", model: "gpt-6-luna", effort: "" }] : []),
    { profile: "Local Models", provider: "openai-compatible", model: "qwen3-32b", effort: "medium" },
  ];

  return {
    listProfiles: async () => ({ profiles, providers: [] }),
    listLoadouts: async () => ({ loadouts, count: loadouts.length }),
    getJobs: async () => jobs,
    listModelChoices: async () => ({ choices }),
    checkProvider: async (profile: { name: string; provider: string; command?: string[] }) => {
      if (state !== "opencode" || profile.name !== "OpenCode" || profile.provider !== "acp" || profile.command?.join(" ") !== "opencode acp") {
        throw new Error("Unexpected connection check in the OpenCode proof fixture.");
      }
      openCodeChecks += 1;
      return openCodeChecks === 1
        ? { success: false, error: "adapter_not_found", message: "OpenCode adapter not found.", installable: "opencode" }
        : { success: true, message: "Connected after install." };
    },
    installAcpAdapter: async (adapter: string) => {
      if (state !== "opencode" || adapter !== "opencode") {
        throw new Error("Unexpected adapter install in the OpenCode proof fixture.");
      }
      openCodeInstalls += 1;
      return await new Promise((resolve) => {
        finishOpenCodeInstall = () => resolve({ success: true, path: "managed" });
      });
    },
  } as unknown as EngineApi;
}

const root = createRoot(document.getElementById("root")!);
let renderRevision = 0;
window.setProvidersProofState = (state) => {
  openCodeChecks = 0;
  openCodeInstalls = 0;
  finishOpenCodeInstall = undefined;
  root.render(
    <TooltipProvider key={renderRevision++}><Providers api={fixtureApi(state)} /></TooltipProvider>,
  );
};

const requestedState = new URLSearchParams(window.location.search).get("state");
const initialState: FixtureState = requestedState === "empty" || requestedState === "long" || requestedState === "chatgpt" || requestedState === "opencode"
  ? requestedState
  : "populated";
window.setProvidersProofState(initialState);
