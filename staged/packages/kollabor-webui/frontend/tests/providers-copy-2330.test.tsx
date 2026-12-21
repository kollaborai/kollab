// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

const profiles = [
  { name: "OpenAI connection", provider: "openai", model: "gpt-4.1" },
  { name: "ChatGPT connection", provider: "openai_responses", model: "gpt-5" },
  { name: "OpenRouter connection", provider: "openrouter", model: "qwen3" },
  { name: "Azure connection", provider: "azure_openai", model: "gpt-4.1" },
];
const api = {
  listProfiles: vi.fn().mockResolvedValue({ profiles, providers: [] }),
  listLoadouts: vi.fn().mockResolvedValue({ loadouts: [] }),
  getJobs: vi.fn().mockResolvedValue({
    default: { use: "", fallback: "" },
    voice: { use: "", fallback: "" },
    utility: { use: "", fallback: "" },
  }),
  listModelChoices: vi.fn().mockResolvedValue({
    choices: [{ profile: "OpenAI connection", provider: "openai", model: "gpt-4.1" }],
  }),
};

let host: HTMLDivElement;
let root: Root;

async function render() {
  await act(async () => {
    root.render(<TooltipProvider><Providers api={api as unknown as EngineApi} /></TooltipProvider>);
  });
  await act(async () => {});
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  vi.clearAllMocks();
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Providers screen copy (#2330)", () => {
  it("uses configured labels for direct providers in provider rows", async () => {
    await render();
    const labels = [
      ["OpenAI connection", "OpenAI API"],
      ["ChatGPT connection", "ChatGPT"],
      ["OpenRouter connection", "OpenRouter"],
      ["Azure connection", "Azure OpenAI"],
    ];

    for (const [name, label] of labels) {
      const providerRow = host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`);
      expect(providerRow?.textContent).toContain(label);
    }
  });

  it("uses a count-free model search placeholder", async () => {
    await render();
    const search = host.querySelector<HTMLInputElement>('[aria-label="Search models"]');

    expect(search?.placeholder).toBe("Search models");
  });
});
