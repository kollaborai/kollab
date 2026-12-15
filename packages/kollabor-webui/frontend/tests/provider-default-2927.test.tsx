// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";
import type { EngineApi } from "@/api";
vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return { Dialog: block, DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));
it("offers the default model field when editing with discovered models", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const profile = { name: "Local", provider: "custom", model: "first", base_url: "http://localhost:1234" };
  const api = { checkProvider: vi.fn().mockResolvedValue({ success: true, models: ["first", "second"] }) };
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[profile]} profile={profile} open initialStep="connect" onOpenChange={() => {}} onSaved={() => {}} />));
  const check = [...host.querySelectorAll("button")].find((button) => button.textContent?.trim() === "Check Connection");
  await act(async () => check?.click());
  expect(host.querySelector<HTMLInputElement>('[aria-label="Model"]')?.value).toBe("first");
  await act(async () => root.unmount()); host.remove();
});

it("sets a different default and unlocks the previous model", async () => {
  const { Providers } = await import("@/components/panels/Providers");
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const profile = { name: "Local", provider: "custom", model: "first", hidden_models: [] };
  const api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [profile] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [] }), getJobs: vi.fn().mockResolvedValue({}),
    listModelChoices: vi.fn().mockResolvedValue({ choices: ["first", "second"].map((model) => ({ profile: "Local", provider: "custom", model })) }),
    updateProfile: vi.fn().mockResolvedValue({}),
  };
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
  const click = async (label: string) => {
    const button = [...host.querySelectorAll("button")].find((item) => item.getAttribute("aria-label") === label || item.textContent?.trim() === label);
    expect(button, label).toBeDefined(); await act(async () => button?.click());
  };
  await click("Local");
  expect(host.querySelector<HTMLButtonElement>('[aria-label="Show first"]')?.disabled).toBe(true);
  await click("Set second as default");
  expect(api.updateProfile).toHaveBeenCalledWith("Local", { model: "second" });
  expect(host.querySelector<HTMLButtonElement>('[aria-label="Show second"]')?.disabled).toBe(true);
  expect(host.querySelector<HTMLButtonElement>('[aria-label="Show first"]')?.disabled).toBe(false);
  await click("Show first");
  expect(api.updateProfile).toHaveBeenCalledWith("Local", { hidden_models: ["first"] });
  await act(async () => root.unmount()); host.remove();
});

it.each(["Set second as default", "Show second"] as const)("keeps a rejected model save visible after provider reload (%s)", async (action) => {
  const { Providers } = await import("@/components/panels/Providers");
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const profile = { name: "Local", provider: "custom", model: "first", hidden_models: [] };
  const choices = ["first", "second"].map((model) => ({ profile: "Local", provider: "custom", model }));
  let finishReloadChoices!: (result: { choices: typeof choices }) => void;
  const reloadChoices = new Promise<{ choices: typeof choices }>((resolve) => { finishReloadChoices = resolve; });
  let signalReloadChoicesStarted!: () => void;
  const reloadChoicesStarted = new Promise<void>((resolve) => { signalReloadChoicesStarted = resolve; });
  let choiceRequests = 0;
  const api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [profile] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [] }), getJobs: vi.fn().mockResolvedValue({}),
    listModelChoices: vi.fn().mockImplementation(() => {
      choiceRequests += 1;
      if (choiceRequests === 1) return Promise.resolve({ choices });
      signalReloadChoicesStarted();
      return reloadChoices;
    }),
    updateProfile: vi.fn().mockRejectedValue(new Error("Provider settings could not be saved.")),
  };
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
  const click = async (label: string) => {
    const button = [...host.querySelectorAll("button")].find((item) => item.getAttribute("aria-label") === label || item.textContent?.trim() === label);
    expect(button, label).toBeDefined(); await act(async () => button?.click());
  };
  await click("Local");
  await click(action);
  await act(async () => { await reloadChoicesStarted; });
  expect(api.listProfiles).toHaveBeenCalledTimes(2);
  if (action === "Set second as default") {
    expect(host.querySelector<HTMLButtonElement>('[aria-label="Show first"]')?.disabled).toBe(true);
    expect(host.querySelector<HTMLButtonElement>('[aria-label="Show second"]')?.disabled).toBe(false);
  } else {
    expect(host.querySelector<HTMLButtonElement>('[aria-label="Show second"]')?.getAttribute("aria-checked")).toBe("true");
  }
  await act(async () => {
    finishReloadChoices({ choices });
    await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toBe("Provider settings could not be saved."));
  });
  await act(async () => root.unmount()); host.remove();
});
