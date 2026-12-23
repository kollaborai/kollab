// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";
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

describe("Providers model labels (#2425)", () => {
  it("wraps the full model identifier instead of truncating the catalog row", async () => {
    const model = "vendor-model-release-with-a-distinguishing-suffix-2026-001";
    const api = {
      listProfiles: async () => ({ profiles: [{ name: "Catalog", provider: "openai-compatible", model }] }),
      listModelChoices: async () => ({ choices: [] }),
      listLoadouts: async () => ({ loadouts: [] }),
      getJobs: async () => ({}),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>);
    });
    await act(async () => {});

    const label = host.querySelector<HTMLElement>("[data-model-row] span");
    expect(label?.textContent).toBe(model);
    expect(label?.className).toContain("break-words");
    expect(label?.className).not.toContain("truncate");
  });

  it("wraps the full model identifier in Add Provider's discovered catalog", async () => {
    const model = "vendor-model-release-with-a-distinguishing-suffix-2026-002";
    const profile = { name: "Catalog", provider: "custom", model: "", base_url: "http://localhost:1234/v1" };
    const api = {
      checkProvider: async () => ({ success: true, message: "Connected", models: [model] }),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<AddProviderDialog api={api} profiles={[profile]} open profile={profile} initialStep="connect" onOpenChange={() => {}} onSaved={() => {}} />);
    });
    await act(async () => {});

    const checkButton = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === "Check Connection");
    if (!checkButton) throw new Error("Missing Check Connection button");
    await act(async () => checkButton.click());

    const label = host.querySelector<HTMLElement>("[data-model-row] span");
    expect(label?.textContent).toBe(model);
    expect(label?.className).toContain("break-words");
    expect(label?.className).not.toContain("truncate");
  });
});
