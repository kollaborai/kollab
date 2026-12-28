// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("a Profile row names its provider and model in both layouts (#3483)", async () => {
  const none = { use: "", fallback: "" };
  const loadouts = [
    { name: "demo-model", provider_profile: "Studio", model: "demo-model" },
    { name: "Second", provider_profile: "openai-oauth", model: "demo-model", effort: "high" },
    { name: "Third", provider_profile: "Deleted Provider", model: "demo-model" },
  ];
  const api = {
    listProfiles: async () => ({ active: "Studio", profiles: ["Studio", "openai-oauth"].map((name) => ({ name, provider: "custom", model: "demo-model" })) }),
    listLoadouts: async () => ({ loadouts, count: loadouts.length }),
    getJobs: async () => ({ default: none, voice: none, utility: none }),
    listModelChoices: async () => ({ choices: [] }),
  } as unknown as EngineApi;
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  await act(async () => root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>));
  await act(async () => {});

  // The narrow list and the wide table are both in the page; the width hides one of them.
  const lines = [...host.querySelectorAll('section[aria-label="Profiles"] p.text-xs')].map((line) => line.textContent);
  for (const line of ["Studio · demo-model", "ChatGPT · demo-model · high", "Deleted Provider · demo-model"]) {
    expect(lines.filter((text) => text === line), line).toHaveLength(2);
  }
  await act(async () => root.unmount());
});
