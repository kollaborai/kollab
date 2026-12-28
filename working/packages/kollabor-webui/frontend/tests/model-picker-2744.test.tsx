// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EngineApi, ModelChoice, Profile } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.matchMedia = (() => ({
    matches: false,
    media: "",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.body.innerHTML = "";
});

const profiles: Profile[] = [
  { name: "Codex", provider: "acp", acp_command: ["codex-acp"] },
  { name: "claude-code", provider: "acp", is_builtin: true, acp_command: ["claude-agent-acp"] },
  { name: "codex-cli", provider: "acp", is_builtin: true, acp_command: ["codex-acp"] },
];
const row = (profile: string, model: string): ModelChoice => ({ profile, provider: "acp", model, effort: "" });

async function open(api: EngineApi, value: Pick<ModelChoice, "profile" | "model" | "effort">) {
  await act(async () => {
    root.render(<ModelPicker api={api} profiles={profiles} value={value} onPick={() => {}} />);
  });
  await act(async () => {
    host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
  });
}

const rail = () => [...document.body.querySelectorAll("nav button")].map((button) => button.getAttribute("aria-label"));

describe("model picker (#2744)", () => {
  it("omits an unadded built-in profile while retaining the added provider", async () => {
    const api = {
      listModelChoices: async () => ({ choices: [row("Codex", "gpt-6-luna"), row("claude-code", "sonnet")] }),
    } as unknown as EngineApi;
    await open(api, { profile: "Codex", model: "gpt-6-luna", effort: "" });

    expect(rail()).toContain("Codex");
    expect(rail()).not.toContain("claude-code");
  });

  it("does not warn about failed discovery for an unadded built-in", async () => {
    const api = {
      listModelChoices: async () => ({
        choices: [row("Codex", "gpt-6-luna")],
        discovery: {
          Codex: { status: "ready" as const },
          "claude-code": { status: "unavailable" as const, message: "not installed" },
        },
      }),
    } as unknown as EngineApi;
    await open(api, { profile: "Codex", model: "gpt-6-luna", effort: "" });

    expect(document.body.textContent).not.toContain("Some model options did not load: claude-code.");
  });

  it("keeps the exact running choice when the session uses a built-in profile", async () => {
    const api = {
      listModelChoices: async () => ({ choices: [row("Codex", "gpt-6-luna"), row("claude-code", "sonnet")] }),
    } as unknown as EngineApi;
    await open(api, { profile: "claude-code", model: "sonnet", effort: "" });

    expect(rail()).toContain("claude-code");
    expect(document.body.querySelector('[role="option"][aria-selected="true"]')?.getAttribute("aria-label")).toBe("sonnet");
  });
});
