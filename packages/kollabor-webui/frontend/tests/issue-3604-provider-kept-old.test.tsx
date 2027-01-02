// @vitest-environment jsdom
// A provider is saved, but the project folder keeps its own older copy: the page says so (#3604).
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { ProfilesDialog } from "@/components/shell/ProfilesDialog";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

const file = "/project/.kollab/config.json";
const line = `Saved. This folder keeps its older settings for team. ${file}`;
const team = { name: "team", provider: "custom", model: "one", base_url: "http://localhost:1234/v1", hidden_models: [], is_builtin: false };
let root: Root;
let kept: string | undefined;
let api: Record<string, ReturnType<typeof vi.fn>>;

const text = () => document.body.textContent ?? "";
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
async function click(label: string) {
  const open = document.querySelector('[role="dialog"]') ?? document;  // the page stays behind an open window
  const buttons = [...open.querySelectorAll<HTMLButtonElement>("button")];
  const target = buttons.find((item) => [item.getAttribute("aria-label"), item.textContent?.trim(), item.querySelector("span")?.textContent].includes(label));
  if (!target) throw new Error(`Missing button: ${label} in ${buttons.map((item) => item.getAttribute("aria-label") ?? item.textContent).join(" | ")}`);
  await act(async () => target.click());
  await settle();
}
async function fill(label: string, value: string) {
  const target = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  kept = file;
  const saved = async () => ({ ...team, ...(kept ? { folder_kept_old: kept } : {}) });
  api = {
    listProfiles: vi.fn(async () => ({ profiles: [team], providers: ["custom"], active: "team" })),
    listModelChoices: vi.fn(async () => ({ choices: ["one", "two"].map((model) => ({ profile: "team", provider: "custom", model, effort: "" })) })),
    listLoadouts: vi.fn(async () => ({ loadouts: [{ name: "one", provider_profile: "team", model: "one", effort: "" }], count: 1 })),
    getJobs: vi.fn(async () => ({ default: { use: "one", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } })),
    updateProfile: vi.fn(saved),
    createProfile: vi.fn(saved),
    checkProvider: vi.fn(async () => ({ success: true, message: "Endpoint is reachable.", models: ["one"] })),
  };
  const host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

async function openProviders() {
  await act(async () => root.render(<TooltipProvider><Providers api={api as unknown as EngineApi} /></TooltipProvider>));
  await settle();
}

it("says it after a change in the provider window, and not after a save that reached the folder", async () => {
  await openProviders();
  for (const [answer, shown] of [[file, true], [undefined, false]] as const) {
    kept = answer;
    await click("Edit");
    await click("Next");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalled();
    expect(text().includes(line)).toBe(shown);
  }
});

it("says it after a model is hidden or made the default", async () => {
  await openProviders();
  await click("Show two");
  expect(api.updateProfile).toHaveBeenLastCalledWith("team", { hidden_models: ["two"] });
  expect(text()).toContain(line);
  kept = undefined;
  await click("Show two");
  expect(text()).not.toContain(line);
});

it("says it after a provider is added", async () => {
  await openProviders();
  await click("Add Provider");
  await click("Custom Endpoint");
  await click("Next");
  await fill("Name", "box");
  await click("Next");
  await fill("Base URL", "http://localhost:1234/v1");
  await click("Check Connection");
  await click("Add Provider");
  expect(api.createProfile).toHaveBeenCalled();
  expect(text()).toContain(line.replace("team", "box"));
});

it("says it in the older profiles window", async () => {
  await act(async () => root.render(
    <ProfilesDialog open onOpenChange={() => {}} api={api as never} profiles={[team] as never} providers={["custom"]} activeProfile="team" onSaved={() => {}} />,
  ));
  await settle();
  await click("Edit team");
  await click("Save Changes");
  expect(api.updateProfile).toHaveBeenCalled();
  expect(text()).toContain(line);
});
