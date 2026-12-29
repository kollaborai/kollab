import { createRoot } from "react-dom/client";
import type { EngineApi, Profile } from "../../src/api";
import { AddProviderDialog } from "../../src/components/panels/AddProviderDialog";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

const seeded: Profile = { name: "local", provider: "custom", model: "qwen3.5-4b", base_url: "http://localhost:1234/v1" };
const proof = { created: [] as unknown[], jobs: [] as unknown[] };
const api = {
  checkProvider: async () => ({ success: true, message: "Connected", models: ["qwen3-32b"] }),
  listModelChoices: async () => ({ choices: [{ profile: "My Server", provider: "custom", model: "qwen3-32b", effort: "" }] }),
  createProfile: async () => ({ name: "My Server", provider: "custom" }),
  createLoadout: async (body: unknown) => { proof.created.push(body); return { name: "qwen3-32b" }; },
  putJobs: async (body: unknown) => { proof.jobs.push(body); return body; },
} as unknown as EngineApi;

Object.assign(window, { firstProfileProof: proof });
createRoot(document.getElementById("root")!).render(
  <TooltipProvider><AddProviderDialog api={api} profiles={[seeded]} hasProfile={false} open onOpenChange={() => {}}
    onSaved={() => { document.querySelector("#result")!.textContent = "Provider saved; first Profile set as Default"; }} /></TooltipProvider>,
);
