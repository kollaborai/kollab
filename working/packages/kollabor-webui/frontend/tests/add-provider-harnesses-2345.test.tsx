// @vitest-environment jsdom
import { readFileSync } from "node:fs";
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
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-content" }, children), DialogDescription: block, DialogFooter: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-footer" }, children), DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const emptyJobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};
const existing: Profile[] = [{ name: "Anthropic", provider: "anthropic", model: "claude-sonnet-5-5" }];

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function renderDialog(props: Record<string, unknown> = {}) {
  await act(async () => root.render(
    <AddProviderDialog
      api={api as unknown as EngineApi}
      profiles={existing}
      open
      onOpenChange={() => {}}
      onSaved={() => {}}
      {...props}
    />,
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
  const target = document.querySelector<HTMLInputElement | HTMLSelectElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    if (target instanceof HTMLInputElement) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      setter?.call(target, value);
    } else {
      target.value = value;
    }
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
    listModelChoices: vi.fn().mockResolvedValue({ choices: [
      { profile: "New Provider", provider: "anthropic", model: "claude-sonnet-5-5", effort: "" },
    ] }),
    createProfile: vi.fn().mockResolvedValue({ name: "New Provider", provider: "anthropic" }),
    updateProfile: vi.fn().mockResolvedValue({ name: "Anthropic", provider: "anthropic" }),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Connected" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Connected", models: ["claude-sonnet-5-5"] }),
    createLoadout: vi.fn().mockResolvedValue({ name: "claude-sonnet-5-5" }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue(structuredClone(emptyJobs)),
    putJobs: vi.fn().mockResolvedValue(emptyJobs),
    panelAction: vi.fn().mockResolvedValue({ ok: true, panel: { context: { oauth_flow_id: "flow-1" } } }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});


const inputValue = (label: string) => document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)?.value;
const tile = (label: string) => [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
  item.querySelector("span")?.textContent === label,
);

describe("Add Provider: OpenCode and Antigravity CLI harnesses (#2345)", () => {
  it("keeps the browser proof runnable from a read-only checkout", () => {
    const proof = readFileSync("tests/add-provider-harnesses-2345.browser.mjs", "utf8");

    expect(proof).toContain('configLoader: "runner"');
    expect(proof).toContain('cacheDir: path.join(cacheRoot, "cache")');
    expect(proof).toContain("process.argv[2]");
  });

  it("scans the browser fixture before opening the proof page", () => {
    const proof = readFileSync("tests/add-provider-harnesses-2345.browser.mjs", "utf8");

    expect(proof).toContain('entries: ["tests/acceptance/add-provider-harnesses-2345.fixture.tsx"]');
    expect(proof).toContain('exclude: ["@aliimam/icons"]');
  });

  it("offers both as harness tiles you can pick", async () => {
    await renderDialog();
    for (const label of ["OpenCode", "Antigravity CLI"]) {
      expect(tile(label)).toBeTruthy();
      expect(tile(label)?.disabled).toBe(false);
      expect(tile(label)?.textContent).not.toContain("Not built yet");
    }
  });

  it.each([
    ["OpenCode", "opencode"],
    ["Antigravity CLI", "agy"],
  ])("saves %s as its own ACP server command", async (label, command) => {
    await renderDialog();
    await click(label);
    await click("Next");
    expect(inputValue("Name")).toBe(label);
    await click("Next");
    expect(inputValue("Command")).toBe(command);
    expect(inputValue("Arguments")).toBe("acp");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith({ name: label, provider: "acp", command: [command, "acp"], env: {} });
  });

  it("reopens a saved OpenCode provider on the OpenCode tile", async () => {
    await renderDialog({ profile: { name: "OC", provider: "acp", acp_command: ["••••••••"], acp_adapter: "opencode" } });
    expect(tile("OpenCode")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("reopens a saved Antigravity CLI provider on the Antigravity tile", async () => {
    await renderDialog({ profile: { name: "AGY", provider: "acp", acp_command: ["agy", "acp"], acp_adapter: "agy" } });
    expect(tile("Antigravity CLI")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("drops a tile's preset arguments when you pick another harness", async () => {
    await renderDialog({ profile: { name: "OC", provider: "acp", acp_command: ["opencode", "acp"], acp_adapter: "opencode" } });
    await click("Codex");
    await click("Next");
    await click("Next");
    expect(inputValue("Command")).toBe("codex-acp");
    expect(inputValue("Arguments")).toBe("");
  });
});
