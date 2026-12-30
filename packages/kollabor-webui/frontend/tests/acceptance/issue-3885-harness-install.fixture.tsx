import { createRoot } from "react-dom/client";
import type { EngineApi } from "../../src/api";
import { AddProviderDialog } from "../../src/components/panels/AddProviderDialog";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

// Add Provider with the OpenCode and Antigravity CLI harness tiles (#2345). Fake API, no engine.
const none = async () => ({});
const api = {
  listAcpAvailability: async () => ({ harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "missing" } }),
  installAcpAdapter: async () => ({ success: true }),
  checkProvider: async () => ({ success: true, message: "Connected", models: ["llama-3.3-70b-versatile", "qwen3-32b"] }),
  createProfile: async (body: unknown) => body,
  updateProfile: none,
  testProfile: none,
  listProfiles: async () => ({ profiles: [], providers: [] }),
  listModelChoices: async () => ({ choices: [] }),
  listLoadouts: async () => ({ loadouts: [], count: 0 }),
  createLoadout: none,
  getJobs: none,
  putJobs: none,
  panelAction: none,
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <TooltipProvider>
    <AddProviderDialog api={api} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />
  </TooltipProvider>,
);
