// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const harness: Profile[] = [{ name: "Claude Code", provider: "acp", model: "", acp_command: ["claude-agent-acp"] } as Profile];
const missing = { success: false, profile: "Claude Code", error: "adapter_not_found", message: "Adapter not found", installable: "claude-code" };

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

const buttons = () => [...document.querySelectorAll<HTMLButtonElement>("button")];
async function click(label: string) {
  const target = buttons().find((item) => item.textContent?.trim() === label);
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: harness, providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
    testProfile: vi.fn().mockResolvedValue(missing),
    installAcpAdapter: vi.fn().mockResolvedValue({ success: true, message: "Adapter installed.", path: "/x" }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Providers offers Install when Check Connection finds no adapter (#2667)", () => {
  it("shows Install, installs the built-in adapter, then checks again", async () => {
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    await click("Check Connection");
    expect(host.textContent).toContain("Kollab needs to install the Claude Code adapter.");
    api.testProfile.mockResolvedValue({ success: true, message: "Connected" });
    await click("Install");
    expect(api.installAcpAdapter).toHaveBeenCalledWith("claude-code");
    expect(api.testProfile).toHaveBeenCalledTimes(2);
    expect(host.textContent).not.toContain("Kollab needs to install");
  });

  it("shows the runtime installation failure returned by the route", async () => {
    api.installAcpAdapter.mockResolvedValue({ success: false, error: "node_install_failed", message: "No internet connection is available to install Node.js." });
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    await click("Check Connection");
    await click("Install");
    expect(host.textContent).toContain("No internet connection is available to install Node.js.");
    expect(document.querySelector('a[href="https://nodejs.org"]')).toBeNull();
  });
});
