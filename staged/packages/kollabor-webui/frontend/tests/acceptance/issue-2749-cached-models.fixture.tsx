import { useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi } from "../../src/api";
import { AddProviderDialog } from "../../src/components/panels/AddProviderDialog";
import { TooltipProvider } from "../../src/components/ui/tooltip";
import "../../src/styles.css";

type Loadout = { name: string; provider_profile: string; model: string };
type Jobs = { default: { use: string } };

const checkedModels = ["gpt-next", "gpt-fast"];
const proof = {
  connectionRequests: [] as unknown[],
  createdProfiles: [] as unknown[],
  catalogReads: [] as Array<{ state: string; models: string[]; more: boolean }>,
  createdLoadouts: [] as Loadout[],
  jobs: [] as Jobs[],
};
Object.assign(window, { issue2749Proof: proof });

const api = {
  checkProvider: async (body: unknown) => {
    proof.connectionRequests.push(body);
    return { success: true, message: "ACP adapter connected.", models: checkedModels };
  },
  createProfile: async (body: unknown) => {
    proof.createdProfiles.push(body);
    return { name: "Runner", provider: "acp" };
  },
  listModelChoices: async () => {
    const found = proof.catalogReads.length > 0;
    const models = found ? checkedModels : [];
    proof.catalogReads.push({ state: found ? "found" : "cached-empty", models, more: false });
    return {
      choices: models.map((model) => ({ profile: "Runner", provider: "acp", model, effort: "" })),
      discovery: { Runner: { status: found ? "ready" : "unavailable", more: false } },
    };
  },
  createLoadout: async (body: unknown) => {
    const loadout = body as Loadout;
    proof.createdLoadouts.push(loadout);
    return { name: loadout.name };
  },
  putJobs: async (body: unknown) => {
    proof.jobs.push(body as Jobs);
    return body;
  },
  updateProfile: async () => undefined,
  panelAction: async () => ({ ok: true }),
} as unknown as EngineApi;

function Fixture() {
  const [open, setOpen] = useState(true);
  const [saved, setSaved] = useState(false);
  const defaultProfile = proof.jobs[proof.jobs.length - 1]?.default.use;
  return <>
    <TooltipProvider>
      <AddProviderDialog api={api} profiles={[]} open={open} onOpenChange={setOpen} onSaved={() => setSaved(true)} />
    </TooltipProvider>
    <main className="mx-auto max-w-3xl space-y-4 p-8">
      <h1 className="text-xl font-semibold">Profiles</h1>
      {saved ? <section aria-label="Saved Profiles">
        <h2 className="font-medium">Runner · Codex</h2>
        {defaultProfile ? <p>Default Profile: {defaultProfile}</p> : <p>No Default Profile</p>}
      </section> : null}
    </main>
  </>;
}

createRoot(document.getElementById("root")!).render(<Fixture />);
