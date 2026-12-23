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
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: ({ children }: { children?: React.ReactNode }) => React.createElement("div", { "data-slot": "dialog-content" }, children),
    DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const COMMAND = "npm install --prefix ~/.local/share/kollab/acp-adapters/claude-0.89.0 --no-save @agentclientprotocol/claude-agent-acp@0.89.0";
const missing = { success: false, message: "Adapter not found", models: [], error: "adapter_not_found", install_command: COMMAND, installable: "claude-code" };

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

const buttons = () => [...document.querySelectorAll<HTMLButtonElement>("button")];
async function click(label: string) {
  const target = buttons().find((item) => item.textContent?.trim() === label)
    ?? buttons().find((item) => item.textContent?.trim().startsWith(label));
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function openConnect() {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await act(async () => {});
  await click("Claude Code");
  await click("Next");
  await click("Next");
  await click("Check Connection");
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    checkProvider: vi.fn().mockResolvedValue(missing),
    installAcpAdapter: vi.fn().mockResolvedValue({ success: true, message: "Installed", path: "/x" }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Install the Claude Code adapter from Add Provider (#2667)", () => {
  it("offers an Install button instead of a command and hides the command behind Show Command", async () => {
    await openConnect();
    expect(host.textContent).toContain("Kollab needs to install the Claude Code adapter.");
    expect(buttons().some((item) => item.textContent?.trim() === "Install")).toBe(true);
    expect(host.textContent).not.toContain(COMMAND);
    await click("Show Command");
    expect(host.textContent).toContain(COMMAND);
  });

  it("installs the adapter through the API, then checks the connection again", async () => {
    await openConnect();
    api.checkProvider.mockResolvedValue({ success: true, message: "ACP adapter connected.", models: [] });
    await click("Install");
    expect(api.installAcpAdapter).toHaveBeenCalledWith("claude-code");
    expect(api.checkProvider).toHaveBeenCalledTimes(2);
    expect(host.textContent).not.toContain("Kollab needs to install");
  });

  it("shows a busy state while installing", async () => {
    await openConnect();
    let finish: (value: unknown) => void = () => {};
    api.installAcpAdapter.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    await click("Install");
    const busy = buttons().find((item) => item.textContent?.includes("Installing"));
    expect(busy?.disabled).toBe(true);
    await act(async () => finish({ success: true, message: "ok", path: "/x" }));
  });

  it("shows the error and does not re-check when the install fails", async () => {
    await openConnect();
    api.installAcpAdapter.mockResolvedValue({ success: false, error: "install_failed", message: "npm failed: EACCES" });
    await click("Install");
    expect(host.textContent).toContain("npm failed: EACCES");
    expect(api.checkProvider).toHaveBeenCalledTimes(1);
  });

  it("says Node.js is needed, with a plain link, when node is missing", async () => {
    await openConnect();
    api.installAcpAdapter.mockResolvedValue({ success: false, error: "node_missing", message: "Node.js is needed to install this adapter." });
    await click("Install");
    expect(host.textContent).toContain("Node.js is needed");
    const link = host.querySelector<HTMLAnchorElement>('a[href="https://nodejs.org"]');
    expect(link).toBeTruthy();
    expect(link?.querySelector("svg")).toBeNull();
  });
});
