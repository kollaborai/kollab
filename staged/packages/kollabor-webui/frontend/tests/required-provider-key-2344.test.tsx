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
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-content" }, children),
    DialogDescription: block,
    DialogFooter: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-footer" }, children),
    DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const existing: Profile[] = [{ name: "Anthropic", provider: "anthropic", model: "claude-sonnet-5-5" }];
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function renderDialog() {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={existing} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await act(async () => {});
}

async function click(label: string) {
  const target = [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim().includes(label),
  );
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}

async function fill(label: string, value: string) {
  const target = document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    setter?.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: existing, providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
    createProfile: vi.fn().mockResolvedValue({ name: "Groq", provider: "custom" }),
    updateProfile: vi.fn().mockResolvedValue({ name: "Anthropic", provider: "anthropic" }),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Connected" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Connected", models: ["llama-test"] }),
    createLoadout: vi.fn().mockResolvedValue({ name: "llama-test" }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
    putJobs: vi.fn().mockResolvedValue({}),
    panelAction: vi.fn().mockResolvedValue({ ok: true, panel: { context: { oauth_flow_id: "flow-1" } } }),
  };
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Add Provider required key (#2344)", () => {
  it("does not save a picked hosted provider without its API key after connection check", async () => {
    await renderDialog();
    await fill("More API providers", "gro");
    await click("Groq");
    await click("Next");
    await click("Next");
    await click("Check Connection");
    await click("Add Provider");

    expect(api.checkProvider).toHaveBeenCalled();
    expect(api.createProfile).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Enter an API key.");
  });
});
