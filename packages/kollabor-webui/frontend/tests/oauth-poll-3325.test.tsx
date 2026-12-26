// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type EngineApi, type Profile } from "@/api";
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

describe("ChatGPT sign-in polling (#3325)", () => {
  it("shows its own quiet sentence while it retries a lost request, never the browser's text", async () => {
    const original = api.panelAction.getMockImplementation()!;
    let polls = 0;
    api.panelAction.mockImplementation((...args: unknown[]) => {
      if (args[2] === "oauth_poll" && ++polls === 1) return Promise.reject(new TypeError("Failed to fetch"));
      return original(...args);
    });
    await render();
    await signIn();
    const retrying = [...host.querySelectorAll('[role="status"]')].find((item) => item.textContent === "Connection interrupted. Retrying…");
    expect(retrying?.className).toContain("text-muted-foreground");
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(host.textContent).not.toContain("Failed to fetch");
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(polls).toBe(2);
    expect(button("Signed In")).toBeTruthy();
    expect(host.textContent).not.toContain("Retrying");
  });

  it("replaces the retry sentence with the reason when the sign-in ends", async () => {
    const original = api.panelAction.getMockImplementation()!;
    let polls = 0;
    api.panelAction.mockImplementation((...args: unknown[]) => {
      if (args[2] !== "oauth_poll") return original(...args);
      return ++polls === 1 ? Promise.reject(new TypeError("Failed to fetch")) : Promise.resolve({ ok: false, message: "Sign-in expired. Start again." });
    });
    await render();
    await signIn();
    expect(host.textContent).toContain("Retrying");
    await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
    expect(host.querySelector('[role="alert"]')?.textContent).toBe("Sign-in expired. Start again.");
    expect(host.textContent).not.toContain("Retrying");
  });

  it("shows expiry and allows a new sign-in", async () => {
    const original = api.panelAction.getMockImplementation()!;
    api.panelAction.mockImplementation((...args: unknown[]) => args[2] === "oauth_poll"
      ? Promise.resolve({ ok: false, message: "Sign-in expired. Start again." }) : original(...args));
    await render();
    await signIn();
    expect(host.textContent).toContain("Sign-in expired. Start again.");
    expect(button("Sign In With ChatGPT")?.disabled).toBe(false);
    const calls = api.panelAction.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(api.panelAction).toHaveBeenCalledTimes(calls);
  });
  it("stops on a client error and offers a restart", async () => {
    const original = api.panelAction.getMockImplementation()!;
    api.panelAction.mockImplementation((...args: unknown[]) => args[2] === "oauth_poll"
      ? Promise.reject(new ApiError("Bad request", 400, null)) : original(...args));
    await render();
    await signIn();
    expect(host.textContent).toContain("Bad request");
    expect(button("Sign In With ChatGPT")?.disabled).toBe(false);
    const calls = api.panelAction.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(api.panelAction).toHaveBeenCalledTimes(calls);
  });
});
