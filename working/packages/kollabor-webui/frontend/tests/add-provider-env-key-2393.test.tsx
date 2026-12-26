// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const div = ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", props, children);
  return { Dialog: div, DialogContent: div, DialogDescription: div, DialogFooter: div, DialogHeader: div, DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children) };
});

let host: HTMLDivElement;
let root: Root;
const api = {
  createProfile: vi.fn().mockResolvedValue({ name: "Work Claude", provider: "anthropic" }),
  updateProfile: vi.fn().mockResolvedValue({ name: "Work Claude", provider: "anthropic" }),
  checkProvider: vi.fn().mockResolvedValue({ success: false, message: "CLAUDE_KEY is not set on this computer. Set it and restart Kollab, or paste the key instead.", models: [] }),
  listModelChoices: vi.fn().mockResolvedValue({ choices: [] }), createLoadout: vi.fn(), listLoadouts: vi.fn().mockResolvedValue({ loadouts: [] }),
  putJobs: vi.fn(), getJobs: vi.fn().mockResolvedValue({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
};
async function click(text: string) {
  const node = [...host.querySelectorAll("button")].find((item) => item.textContent?.trim().includes(text));
  if (!node) throw new Error(`missing ${text}`);
  await act(async () => node.click());
}
async function fill(label: string, value: string) {
  const node = host.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!node) throw new Error(`missing ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(node, value);
    node.dispatchEvent(new Event("input", { bubbles: true }));
    node.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api.checkProvider.mockResolvedValue({ success: false, message: "CLAUDE_KEY is not set on this computer. Set it and restart Kollab, or paste the key instead.", models: [] });
  await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />));
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.clearAllMocks(); });

describe("provider key environment choice (#2393)", () => {
  it("shows the derived variable, disables the key, and sends only api_key_env", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["claude"] });
    await click("Anthropic API"); await click("Next"); await fill("Name", "Work Claude"); await click("Next");
    expect(host.textContent).toContain("Read the key from KOLLAB_WORK_CLAUDE_API_KEY instead");
    const checkbox = host.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    await act(async () => { checkbox.click(); });
    expect(host.querySelector<HTMLInputElement>('[aria-label="API Key"]')?.disabled).toBe(true);
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ api_key_env: "KOLLAB_WORK_CLAUDE_API_KEY" }));
    expect(api.createProfile.mock.calls[0][0]).not.toHaveProperty("api_key");
  });
  it("shows the missing-variable response from Check Connection", async () => {
    await click("Anthropic API"); await click("Next"); await fill("Name", "Work Claude"); await click("Next");
    await act(async () => host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    await click("Check Connection");
    expect(api.checkProvider).toHaveBeenCalledWith(expect.objectContaining({ api_key_env: "KOLLAB_WORK_CLAUDE_API_KEY" }));
    expect(host.textContent).toContain("CLAUDE_KEY is not set");
  });
  it("opens an environment-backed Provider with the choice checked", async () => {
    await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open profile={{ name: "Work Claude", provider: "anthropic", model: "claude", api_key_env: "KOLLAB_WORK_CLAUDE_API_KEY" }} onOpenChange={() => {}} onSaved={() => {}} initialStep="connect" />));
    expect(host.querySelector<HTMLInputElement>('input[type="checkbox"]')?.checked).toBe(true);
    expect(host.querySelector<HTMLInputElement>('[aria-label="API Key"]')?.disabled).toBe(true);
  });
  it("keeps a saved variable name when the Provider is edited", async () => {
    await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open profile={{ name: "Work Claude", provider: "anthropic", model: "claude", api_key_env: "TEAM_CLAUDE_KEY" }} onOpenChange={() => {}} onSaved={() => {}} initialStep="connect" />));
    expect(host.textContent).toContain("Read the key from TEAM_CLAUDE_KEY instead");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalledWith("Work Claude", expect.objectContaining({ api_key_env: "TEAM_CLAUDE_KEY" }));
  });
  it("asks for a key when the variable is unticked on edit", async () => {
    await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open profile={{ name: "Work Claude", provider: "anthropic", model: "claude", api_key_env: "TEAM_CLAUDE_KEY" }} onOpenChange={() => {}} onSaved={() => {}} initialStep="connect" />));
    await act(async () => host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    await click("Save Provider");
    expect(host.textContent).toContain("Enter an API key.");
    expect(api.updateProfile).not.toHaveBeenCalled();
  });
});
