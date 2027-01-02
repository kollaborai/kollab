// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return { Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", { role: "dialog" }, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block, DialogTitle: block };
});

let host: HTMLDivElement;
let root: Root;
const button = (label: string) => host.querySelector(`button[aria-label="${label}"]`);
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.useRealTimers(); });

describe("empty ACP availability (#3931)", () => {
  it("keeps Add Provider open without offering Install until a missing result arrives", async () => {
    const listAcpAvailability = vi.fn().mockResolvedValueOnce({}).mockResolvedValueOnce({})
      .mockResolvedValue({ harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "unknown" } });
    const api = { listAcpAvailability } as unknown as EngineApi;
    await act(async () => root.render(<AddProviderDialog api={api} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />));
    expect(host.querySelector('[role="dialog"]')).not.toBeNull();
    expect(host.textContent).toContain("Claude Code");
    expect(host.querySelector('[aria-label^="Install "]')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(host.querySelector('[role="dialog"]')).not.toBeNull();
    expect(host.querySelector('[aria-label^="Install "]')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(button("Install Claude Code")).not.toBeNull();
    expect(button("Install Codex")).toBeNull();
    expect(button("Install OpenCode")).toBeNull();
  });
});
