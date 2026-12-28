// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-content" }, children),
    DialogDescription: block,
    DialogFooter: block,
    DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Providers Check Connection failure text (#2711)", () => {
  it("shows the engine's message, not its error code", async () => {
    const message = "ACP authentication is required. Log in to the configured harness and retry.";
    const api = {
      listProfiles: async () => ({ profiles: [{ name: "claude-code", provider: "acp", model: "", acp_command: ["claude-agent-acp"] }] }),
      listModelChoices: async () => ({ choices: [] }),
      listLoadouts: async () => ({ loadouts: [] }),
      getJobs: async () => ({}),
      testProfile: async () => ({ success: false, profile: "claude-code", error: "authentication_required", message }),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>);
    });
    await act(async () => {});

    const check = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === "Check Connection");
    if (!check) throw new Error("Missing Check Connection button");
    await act(async () => check.click());
    await act(async () => {});

    expect(host.textContent).toContain(message);
    expect(host.textContent).not.toContain("authentication_required");
  });
});
