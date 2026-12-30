// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

it("shows progress and blocks duplicate checks while a harness responds", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let finish!: (value: { success: boolean; message: string }) => void;
  const testProfile = vi.fn(() => new Promise<{ success: boolean; message: string }>((resolve) => { finish = resolve; }));
  const api = {
    listProfiles: async () => ({ profiles: [{ name: "Codex", provider: "acp", model: "", acp_adapter: "codex-acp" }] }),
    listModelChoices: async () => ({ choices: [] }),
    listLoadouts: async () => ({ loadouts: [] }),
    getJobs: async () => ({}), testProfile,
  } as unknown as EngineApi;
  try {
    await act(async () => { root.render(<TooltipProvider><Providers api={api} /></TooltipProvider>); });
    const check = [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.trim() === "Check Connection");
    if (!check) throw new Error("Missing check button");
    await act(async () => { check.click(); });
    expect(host.textContent).toContain("Checking connection");
    expect(check.disabled).toBe(true);
    expect(testProfile).toHaveBeenCalledTimes(1);
    await act(async () => { finish({ success: true, message: "Connected" }); });
    expect(host.textContent).toContain("Connected");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
