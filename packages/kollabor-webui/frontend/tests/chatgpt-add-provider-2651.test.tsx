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
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const emptyJobs = { default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } };

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;
let finishResult: Record<string, unknown>;

function button(label: string) {
  return [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim() === label,
  );
}
async function click(label: string) {
  const target = button(label) ?? [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.textContent?.trim().startsWith(label),
  );
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function render(profiles: Profile[] = []) {
  await act(async () => root.render(
    <AddProviderDialog api={api as unknown as EngineApi} profiles={profiles} open onOpenChange={() => {}} onSaved={() => {}} />,
  ));
  await act(async () => {});
}
async function signIn() {
  await click("ChatGPT");
  await click("Next");
  await click("Next");
  await click("Sign In With ChatGPT");
  await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
}

beforeEach(() => {
  vi.useFakeTimers();
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  finishResult = { ok: true, message: "Provider ready: profile 'openai-oauth' (openai_responses), model gpt-5.6-luna, active now." };
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [
      { profile: "openai-oauth", provider: "openai_responses", model: "gpt-5.6-luna", effort: "" },
    ] }),
    createProfile: vi.fn().mockRejectedValue(new Error("Model is required")),
    checkProvider: vi.fn().mockRejectedValue(new Error("This provider must be connected through its sign-in flow")),
    createLoadout: vi.fn().mockResolvedValue({ name: "gpt-5.6-luna" }),
    putJobs: vi.fn().mockResolvedValue(emptyJobs),
    panelAction: vi.fn().mockImplementation(async (_session: string, _panel: string, action: string) => {
      if (action === "oauth_start") {
        return { ok: true, panel: { context: { oauth_flow_id: "flow-1", user_code: "WK7Q-VA31P", oauth_status: "waiting" } } };
      }
      if (action === "oauth_poll") {
        return { ok: true, status: "signed_in", panel: { context: { oauth_flow_id: "flow-1", oauth_status: "signed_in", oauth_message: "Signed in to ChatGPT." } } };
      }
      if (action === "finish") return finishResult;
      return { ok: true };
    }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("Add Provider saves a ChatGPT sign-in (#2651)", () => {
  it("shows Signed In once the sign-in flow reports signed_in", async () => {
    await render();
    await signIn();
    expect(button("Signed In")).toBeTruthy();
    expect(button("Waiting for Sign-In")).toBeFalsy();
  });

  it("does not offer Check Connection for ChatGPT, since the sign-in is the check", async () => {
    await render();
    await signIn();
    expect(button("Check Connection")).toBeFalsy();
    expect(api.checkProvider).not.toHaveBeenCalled();
  });

  it("saves through the setup panel's finish action with the signed-in flow", async () => {
    await render();
    await signIn();
    await click("Add Provider");
    expect(api.panelAction).toHaveBeenCalledWith("", "setup", "finish", {
      values: { provider: "OpenAI (sign in with ChatGPT)" },
      oauth_flow_id: "flow-1",
    });
    expect(api.createProfile).not.toHaveBeenCalled();
    expect(api.createLoadout).toHaveBeenCalledWith({ name: "gpt-5.6-luna", provider_profile: "openai-oauth", model: "gpt-5.6-luna" });
    expect(host.textContent).not.toContain("Model is required");
  });

  it("shows the setup panel's error and keeps the dialog open when finish fails", async () => {
    finishResult = { ok: false, message: "Sign in with ChatGPT before saving this profile." };
    await render();
    await signIn();
    await click("Add Provider");
    expect(host.textContent).toContain("Sign in with ChatGPT before saving this profile.");
    expect(api.createLoadout).not.toHaveBeenCalled();
  });
});
