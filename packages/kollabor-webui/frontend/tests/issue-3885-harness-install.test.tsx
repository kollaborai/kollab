// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return { Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block };
});

let host: HTMLDivElement;
let root: Root;
let api: { listAcpAvailability: ReturnType<typeof vi.fn>; installAcpAdapter: ReturnType<typeof vi.fn> };
const button = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
async function render(open = true) {
  await act(async () => root.render(<AddProviderDialog api={api as unknown as EngineApi} profiles={[]} open={open} onOpenChange={() => {}} onSaved={() => {}} />));
}
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = { listAcpAvailability: vi.fn().mockResolvedValue({ harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "unknown", antigravity: "missing" } }),
    installAcpAdapter: vi.fn().mockResolvedValue({ success: true }) };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.useRealTimers(); vi.restoreAllMocks(); });

describe("Install missing supported harnesses in Add Provider (#3885)", () => {
  it("offers only confirmed missing supported harnesses without starting a connection check", async () => {
    await render();
    expect(button("Install Claude Code")).not.toBeNull();
    expect(button("Install Codex")).toBeNull();
    expect(button("Install OpenCode")).toBeNull();
    expect(button("Install Antigravity CLI")).toBeNull();
  });
  it("installs only when clicked, shows progress, and rechecks without a prompt", async () => {
    let finish!: (value: unknown) => void;
    api.installAcpAdapter.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    await render();
    api.listAcpAvailability.mockResolvedValue({ harnesses: { "claude-code": "available" } });
    await act(async () => button("Install Claude Code")!.click());
    expect(api.installAcpAdapter).toHaveBeenCalledWith("claude-code");
    expect(button("Installing Claude Code")?.disabled).toBe(true);
    expect(button("Installing Claude Code")?.textContent).toContain("Installing");
    await act(async () => finish({ success: true }));
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(2);
    expect(button("Install Claude Code")).toBeNull();
  });
  it("rechecks after an in-flight install when the dialog closes and reopens", async () => {
    let finish!: (value: unknown) => void;
    api.installAcpAdapter.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    api.listAcpAvailability.mockResolvedValueOnce({ harnesses: { "claude-code": "missing" } })
      .mockResolvedValueOnce({ harnesses: { "claude-code": "missing" } })
      .mockResolvedValue({ harnesses: { "claude-code": "available" } });
    await render();
    await act(async () => button("Install Claude Code")!.click());
    await render(false);
    await render(true);
    expect(button("Installing Claude Code")?.disabled).toBe(true);
    await act(async () => finish({ success: true }));
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(3);
    expect(button("Install Claude Code")).toBeNull();
  });
  it("leaves a retry and safe error when installation fails", async () => {
    api.installAcpAdapter.mockResolvedValue({ success: false, error: "node_missing", message: "sensitive path or terminal guidance" });
    await render();
    await act(async () => button("Install Claude Code")!.click());
    expect(host.textContent).toContain("Installation could not finish. Try again.");
    expect(host.textContent).not.toContain("sensitive path");
    expect(button("Install Claude Code")?.disabled).toBe(false);
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(1);
  });
  it("refreshes an unknown result and stops once availability is known", async () => {
    vi.useFakeTimers();
    api.listAcpAvailability.mockResolvedValueOnce({ harnesses: { "claude-code": "unknown" } })
      .mockResolvedValue({ harnesses: { "claude-code": "missing" } });
    await render();
    expect(button("Install Claude Code")).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(button("Install Claude Code")).not.toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(2);
  });
  it("stops checking while hidden and resumes when visible", async () => {
    vi.useFakeTimers();
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
    api.listAcpAvailability.mockResolvedValue({ harnesses: { "claude-code": "unknown" } });
    await render();
    hidden.mockReturnValue(true);
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(1);
    hidden.mockReturnValue(false);
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(2);
  });
  it("caps unresolved checks", async () => {
    vi.useFakeTimers();
    api.listAcpAvailability.mockResolvedValue({ harnesses: { "claude-code": "unknown" } });
    await render();
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
    expect(api.listAcpAvailability).toHaveBeenCalledTimes(10);
    expect(button("Install Claude Code")).toBeNull();
  });
  it("does not report a missing harness when the availability request fails", async () => {
    api.listAcpAvailability.mockRejectedValue(new Error("timeout"));
    await render();
    expect(button("Install Claude Code")).toBeNull();
  });
});
