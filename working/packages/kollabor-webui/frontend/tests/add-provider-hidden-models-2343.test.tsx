// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", props, children),
    DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const found = ["qwen3-32b", "qwen3-coder-30b", "llama-4-scout"];
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function renderDialog(props: Record<string, unknown> = {}) {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} {...props} />,
  ));
  await act(async () => {});
}
async function click(label: string) {
  const target = [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim() === label || item.querySelector("span")?.textContent === label,
  );
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function fill(label: string, value: string) {
  const target = document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const toggle = (model: string) => document.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="Show ${model}"]`);
const on = (model: string) => toggle(model)?.getAttribute("aria-checked") === "true";
async function connectLocalModels() {
  await renderDialog();
  await click("Custom Endpoint");
  await click("Next");
  await fill("Name", "Local Models");
  await click("Next");
  await fill("Base URL", "http://localhost:1234/v1");
  await click("Check Connection");
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listModelChoices: vi.fn().mockResolvedValue({ choices: [{ profile: "Local Models", provider: "custom", model: "qwen3-32b", effort: "" }] }),
    createProfile: vi.fn().mockResolvedValue({ name: "Local Models", provider: "custom" }),
    updateProfile: vi.fn().mockResolvedValue({ name: "Local Models", provider: "custom" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Endpoint is reachable.", models: found }),
    createLoadout: vi.fn().mockResolvedValue({ name: "qwen3-32b" }),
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

describe("Add Provider: choose which models show (#2343)", () => {
  it("saves a model you switch off as hidden", async () => {
    await connectLocalModels();
    expect(host.textContent).not.toContain("Not built yet");
    expect(found.every(on)).toBe(true);
    await click("Show llama-4-scout");
    expect(on("llama-4-scout")).toBe(false);
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ model: "qwen3-32b", hidden_models: ["llama-4-scout"] }));
  });

  it("keeps the default model on", async () => {
    await connectLocalModels();
    expect(toggle("qwen3-32b")?.disabled).toBe(true);
    expect(on("qwen3-32b")).toBe(true);
    expect(toggle("qwen3-32b")?.closest("[data-model-row]")?.textContent).toContain("Default");
  });

  it("All Off leaves only the default on, and All On brings every model back", async () => {
    await connectLocalModels();
    await click("All Off");
    expect(found.map(on)).toEqual([true, false, false]);
    await click("All On");
    expect(found.every(on)).toBe(true);
    await click("Add Provider");
    expect(api.createProfile.mock.calls[0][0]).not.toHaveProperty("hidden_models");
  });

  it("All Off switches off only the models the search shows", async () => {
    await connectLocalModels();
    await fill("Search models", "coder");
    await click("All Off");
    await fill("Search models", "");
    expect(found.map(on)).toEqual([true, false, true]);
  });

  it("reopens a saved provider with its hidden models off and saves the change", async () => {
    const profile: Profile = { name: "Local Models", provider: "custom", model: "qwen3-32b", base_url: "http://localhost:1234/v1", hidden_models: ["llama-4-scout"] };
    await renderDialog({ profile, initialStep: "connect" });
    await click("Check Connection");
    expect(on("llama-4-scout")).toBe(false);
    await click("Show llama-4-scout");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalledWith("Local Models", expect.objectContaining({ hidden_models: [] }));
  });
});
