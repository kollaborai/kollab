// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, ModelChoice, PanelPicker, Profile, Session } from "@/api";
import { PanelHost } from "@/components/panels/PanelHost";
import { SessionSettings } from "@/components/panels/SessionSettings";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));
vi.mock("@/hooks/use-role-bundles", () => ({ useRoleBundles: () => [] }));
vi.mock("@/components/panels/VersionsSection", () => ({ VersionsSection: () => null }));

let host: HTMLDivElement;
let root: Root;
const session = { session_id: "issuer", workspace: "/work" } as Session;
const panel: PanelPicker = {
  panel: "connect", kind: "picker", title: "Network",
  rows: [{ id: "request-1", label: "Device" }],
  row_actions: [{ id: "approve", label: "Accept" }],
};

async function click(label: string) {
  const button = [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === label);
  if (!button) throw new Error(`Missing button: ${label}`);
  button.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  await act(async () => button.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

describe("panel success colors (#3057)", () => {
  it("uses the highlight for a successful panel action and keeps failures destructive", async () => {
    let ok = true;
    const api = {
      getPanel: vi.fn(async () => panel),
      panelAction: vi.fn(async () => ({ ok, message: ok ? "Device can now message" : "Action failed", panel })),
    };
    await act(async () => root.render(<PanelHost api={api as unknown as EngineApi} session={session} profiles={[]} open onOpenChange={() => {}} tab="network" onTabChange={() => {}} intent={null} onChanged={() => {}} onSessionUpdated={() => {}} />));
    await act(async () => {});
    await click("Access");
    await click("Accept");
    const success = document.querySelector('[role="status"]');
    expect(success?.textContent).toContain("Device can now message");
    expect(success?.className).toContain("text-highlight");
    expect(success?.className).not.toContain("emerald");
    ok = false;
    await click("Accept");
    expect(document.querySelector('[role="status"]')?.className).toContain("text-destructive");
  });

  it("uses highlight for the connected tick and the applied settings notice", async () => {
    const choice: ModelChoice = {
      profile: "OpenAI",
      provider: "openai",
      model: "gpt-6-luna",
      effort: "max",
    };
    const updated = { ...session, profile: choice.profile, model: choice.model, effort: choice.effort };
    const profiles: Profile[] = [{ name: choice.profile, provider: choice.provider, model: choice.model }];
    const api = {
      getSessionState: vi.fn(async () => ({})),
      listModelChoices: vi.fn(async () => ({ choices: [choice] })),
      setSessionProfile: vi.fn(async () => updated),
    };
    await act(async () => root.render(<SessionSettings api={api as unknown as EngineApi} session={session} profiles={profiles} onSessionUpdated={() => {}} />));
    const connected = [...host.querySelectorAll("div")].find((item) => item.textContent?.trim() === "Connected");
    expect(connected?.querySelector("svg")?.getAttribute("class")).toContain("text-highlight");
    const model = host.querySelector('button[aria-label="Model"]');
    expect(model, "the model is selected with the shared picker").toBeTruthy();
    await act(async () => (model as HTMLButtonElement).click());
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    const option = [...document.querySelectorAll('[role="option"]')].find((item) => item.getAttribute("aria-label") === choice.model);
    expect(option, "the picker offers the selected model").toBeTruthy();
    await act(async () => (option as HTMLElement).click());
    const success = document.querySelector('[role="status"]');
    expect(success?.textContent).toContain("Session settings applied");
    expect(success?.className).toContain("text-highlight");
    expect(success?.className).not.toContain("emerald");
  });
});
