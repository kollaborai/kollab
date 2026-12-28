// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? block({ children }) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block,
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = {
    createProfile: vi.fn().mockResolvedValue({ name: "Runner", provider: "acp" }),
    listModelChoices: vi.fn()
      .mockResolvedValueOnce({ choices: [], discovery: { Runner: { status: "partial", more: true } } })
      .mockResolvedValue({ choices: [{ profile: "Runner", provider: "acp", model: "gpt-next", effort: "" }], discovery: { Runner: { status: "ready", more: false } } }),
    checkProvider: vi.fn(), createLoadout: vi.fn().mockResolvedValue({ name: "gpt-next" }),
    putJobs: vi.fn().mockResolvedValue({}), updateProfile: vi.fn(), panelAction: vi.fn(),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.useRealTimers(); vi.restoreAllMocks(); });

async function click(label: string) {
  const target = [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim().includes(label));
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function fill(label: string, value: string) {
  const target = document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

it("creates and defaults the first Profile when an ACP catalog finishes loading after save", async () => {
  await act(async () => root.render(<AddProviderDialog
    api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}}
  />));
  await click("Codex"); await click("Next"); await fill("Name", "Runner"); await click("Next");
  vi.useFakeTimers();
  await fill("Command", "runner"); await click("Add Provider");
  await act(async () => { await vi.advanceTimersByTimeAsync(250); });
  await act(async () => {});

  expect(api.listModelChoices).toHaveBeenCalledTimes(2);
  expect(api.createLoadout).toHaveBeenCalledWith({ name: "gpt-next", provider_profile: "Runner", model: "gpt-next" });
  expect(api.putJobs).toHaveBeenCalledWith({ default: { use: "gpt-next" } });
});
