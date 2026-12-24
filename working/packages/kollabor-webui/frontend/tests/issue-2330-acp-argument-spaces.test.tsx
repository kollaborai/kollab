// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? block({ children }) : null,
    DialogContent: block,
    DialogDescription: block,
    DialogFooter: block,
    DialogHeader: block,
    DialogTitle: block,
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const profiles: Profile[] = [];
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function click(label: string) {
  const target = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim().includes(label),
  );
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function fill(label: string, value: string) {
  const target = host.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  api = {
    createProfile: vi.fn().mockResolvedValue({ name: "Runner", provider: "acp" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Connected", models: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("preserves a quoted argument containing spaces for checks and saves", async () => {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={profiles} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await click("Codex");
  await click("Next");
  await fill("Name", "Runner");
  await click("Next");
  await fill("Command", "runner");
  await fill("Arguments", '--config "/opt/data/My Config.json"');
  const command = ["runner", "--config", "/opt/data/My Config.json"];
  await click("Check Connection");
  expect(api.checkProvider).toHaveBeenCalledWith(expect.objectContaining({ command }));
  await click("Add Provider");
  expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ command }));
});
