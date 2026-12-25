// @vitest-environment jsdom
// #3352: a fresh install lists the seeded `local` provider, so "no providers yet" never held and the first provider a
// person added got no Profile. What counts is whether a Profile exists.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { EngineApi, Loadout, Profile } from "@/api";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", { role: "dialog" }, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const jobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};
/** What a fresh install's config holds before anyone adds a provider (config_utils.DEFAULT_LLM_PROFILES). */
const seeded: Profile = { name: "local", provider: "custom", model: "qwen3.5-4b", base_url: "http://localhost:1234/v1" };
const savedProfile = { name: "Work", provider_profile: "local", model: "qwen3.5-4b" } as Loadout;

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [seeded], providers: [] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue(structuredClone(jobs)),
    putJobs: vi.fn().mockResolvedValue(jobs),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [
      { profile: "My Server", provider: "custom", model: "qwen3-32b", effort: "" },
    ] }),
    createProfile: vi.fn().mockResolvedValue({ name: "My Server", provider: "custom" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b"] }),
    createLoadout: vi.fn().mockResolvedValue({ name: "qwen3-32b" }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

/** The newest button with that label: the dialog's own Add Provider comes after the page's. */
async function click(label: string) {
  const target = [...host.querySelectorAll<HTMLButtonElement>("button")]
    .filter((item) => item.getAttribute("aria-label") === label || item.textContent?.trim().includes(label))
    .at(-1);
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function fill(label: string, value: string) {
  const target = host.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function addCustomEndpoint() {
  await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
  await act(async () => {});
  await click("Add Provider");
  await click("Custom Endpoint");
  await click("Next");
  await fill("Name", "My Server");
  await click("Next");
  await fill("Base URL", "http://127.0.0.1:9000/v1");
  await click("Check Connection");
  await click("Add Provider");
}

it("creates the first Profile and sets it as Default when only the seeded provider exists", async () => {
  await addCustomEndpoint();
  expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ name: "My Server", model: "qwen3-32b" }));
  expect(api.createLoadout).toHaveBeenCalledWith({ name: "qwen3-32b", provider_profile: "My Server", model: "qwen3-32b" });
  expect(api.putJobs).toHaveBeenCalledWith({ default: { use: "qwen3-32b" } });
});

it("leaves Profiles and the Default alone when a Profile already exists", async () => {
  api.listLoadouts.mockResolvedValue({ loadouts: [savedProfile], count: 1 });
  await addCustomEndpoint();
  expect(api.createProfile).toHaveBeenCalled();
  expect(api.createLoadout).not.toHaveBeenCalled();
  expect(api.putJobs).not.toHaveBeenCalled();
});
