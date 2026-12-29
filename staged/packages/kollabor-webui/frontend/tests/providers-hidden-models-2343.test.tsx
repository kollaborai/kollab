// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const profile = { name: "Local Models", provider: "custom", model: "qwen3-32b", base_url: "http://localhost:1234/v1", hidden_models: ["nomic-embed-text"] };
// The engine leaves a hidden model out of the pickers' choices.
const choice = (model: string) => ({ profile: "Local Models", provider: "custom", model, effort: "" });
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function render() {
  await act(async () => { root.render(<TooltipProvider><Providers api={api as unknown as EngineApi} /></TooltipProvider>); });
  await act(async () => {});
}
async function click(label: string) {
  const item = [...document.querySelectorAll<HTMLButtonElement>("button")].find((button) =>
    button.getAttribute("aria-label") === label || button.textContent?.trim() === label,
  );
  if (!item) throw new Error(`Missing button: ${label}`);
  await act(async () => item.click());
}
const on = (model: string) => document.querySelector(`[role="switch"][aria-label="Show ${model}"]`)?.getAttribute("aria-checked") === "true";

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [profile], providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [choice("qwen3-32b"), choice("llama-4-scout")] }),
    updateProfile: vi.fn().mockResolvedValue(profile),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Connected" }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
    putJobs: vi.fn().mockResolvedValue({}),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Providers: choose which models show (#2343)", () => {
  it("lists hidden models switched off, so they can come back", async () => {
    await render();
    await click("Local Models");
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.querySelectorAll("[data-model-row]")).toHaveLength(3);
    expect(details?.textContent).not.toContain("Not built yet");
    expect([on("qwen3-32b"), on("llama-4-scout"), on("nomic-embed-text")]).toEqual([true, true, false]);
  });

  it("counts hidden models in the Provider list the same as in its details", async () => {
    await render();
    expect(host.textContent).toContain("Custom Endpoint · 3 models");
  });

  it("saves each switch at once, keeping earlier changes", async () => {
    await render();
    await click("Local Models");
    await click("Show llama-4-scout");
    expect(on("llama-4-scout")).toBe(false);
    await click("Show nomic-embed-text");
    expect(api.updateProfile).toHaveBeenNthCalledWith(1, "Local Models", { hidden_models: ["nomic-embed-text", "llama-4-scout"] });
    expect(api.updateProfile).toHaveBeenNthCalledWith(2, "Local Models", { hidden_models: ["llama-4-scout"] });
  });

  it("keeps the default model on", async () => {
    await render();
    await click("Local Models");
    await click("All Off");
    expect(api.updateProfile).toHaveBeenCalledWith("Local Models", { hidden_models: ["nomic-embed-text", "llama-4-scout"] });
    expect(on("qwen3-32b")).toBe(true);
  });
});
