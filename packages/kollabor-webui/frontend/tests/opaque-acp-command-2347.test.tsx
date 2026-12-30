// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

it("preserves an opaque saved command on save/check and replaces it only in full", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const profile = { name: "Harness", provider: "acp", acp_command: ["••••••••"], acp_adapter: "ACP adapter configured" };
  const api = {
    updateProfile: vi.fn().mockResolvedValue(profile),
    checkProvider: vi.fn().mockResolvedValue({ success: true, models: [] }),
  };
  const click = async (text: string) => {
    const button = [...document.querySelectorAll("button")].find((item) => item.textContent === text);
    expect(button).toBeTruthy();
    await act(async () => button!.click());
  };
  const input = (label: string) => document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)!;
  const fill = async (label: string, value: string) => {
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input(label), value);
      input(label).dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  try {
    await act(async () => root.render(<AddProviderDialog
      api={api as unknown as EngineApi} profile={profile} profiles={[profile]}
      open initialStep="connect" onOpenChange={() => {}} onSaved={() => {}}
    />));
    expect(document.body.textContent).toContain("The saved command and arguments are hidden by the engine.");
    expect(document.body.textContent).toContain("Recognized adapter: ACP adapter configured");
    expect(document.querySelector('[aria-label="Command"]')).toBeNull();
    await click("Check Connection");
    expect(api.checkProvider).toHaveBeenCalledWith(expect.objectContaining({
      profile_name: "Harness", provider: "acp", command: ["••••••••"],
    }));
    await click("Save Provider");
    const unchangedUpdate = api.updateProfile.mock.calls[0]?.[1] as Record<string, unknown> | undefined;
    expect(unchangedUpdate).toBeTruthy();
    expect(unchangedUpdate).not.toHaveProperty("command");
    await click("Replace command and arguments");
    expect(input("Command").value).toBe("");
    await fill("Command", "replacement-runner");
    await fill("Arguments", "--mode plan");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenLastCalledWith("Harness", {
      command: ["replacement-runner", "--mode", "plan"],
    });
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
