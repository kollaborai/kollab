// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, ModelChoice, Profile } from "../src/api";
import { marks } from "../src/components/icons/ProviderMark";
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
  Element.prototype.scrollIntoView = () => {};
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.body.innerHTML = "";
});

// Profiles as Settings > Providers saves them: the engine reports each harness's adapter.
const profiles: Profile[] = [
  { name: "Codex", provider: "acp", acp_adapter: "codex-acp" },
  { name: "Claude Code", provider: "acp", acp_adapter: "claude-agent-acp" },
  { name: "Local", provider: "openai_compatible", base_url: "http://localhost:1234/v1" },
];
const row = (profile: string, model: string, provider = "acp"): ModelChoice => ({ profile, provider, model, effort: "" });
const choices: ModelChoice[] = [
  row("Codex", "gpt-6.1-terra"),
  row("Claude Code", "sonnet"),
  row("Local", "qwen", "openai_compatible"),
];

async function open(value: Pick<ModelChoice, "profile" | "model" | "effort">, withProfiles = profiles, withChoices = choices) {
  const api = { listModelChoices: vi.fn(async () => ({ choices: withChoices })) } as unknown as EngineApi;
  await act(async () => {
    root.render(<ModelPicker api={api} profiles={withProfiles} value={value} onPick={() => {}} />);
  });
  await act(async () => {
    host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
  });
}
const railMark = (name: string) => document.body.querySelector<HTMLImageElement>(`nav button[aria-label="${name}"] img`);
const rowMark = (group: string) => document.body.querySelector<HTMLImageElement>(`[role="group"][aria-label="${group}"] [role="option"] img`);
const chipMark = () => host.querySelector<HTMLImageElement>('button[aria-label="Model"] img');

describe("model picker marks (#2766)", () => {
  it("shows the Codex mark for a Profile named Codex in the rail, its rows and the chip", async () => {
    await open({ profile: "Codex", model: "gpt-6.1-terra", effort: "" });
    expect(railMark("Codex")?.getAttribute("src")).toBe(marks.codex);
    expect(rowMark("Codex")?.getAttribute("src")).toBe(marks.codex);
    expect(chipMark()?.getAttribute("src")).toBe(marks.codex);
  }, 15_000);

  it("shows the Claude mark for a Profile named Claude Code", async () => {
    await open({ profile: "Claude Code", model: "sonnet", effort: "" });
    expect(railMark("Claude Code")?.getAttribute("src")).toBe(marks.claude);
    expect(rowMark("Claude Code")?.getAttribute("src")).toBe(marks.claude);
    expect(chipMark()?.getAttribute("src")).toBe(marks.claude);
  });

  it("keeps the letter tile for a custom endpoint, as the Providers list shows no mark for it", async () => {
    await open({ profile: "Local", model: "qwen", effort: "" });
    expect(railMark("Local")).toBeNull();
    expect(document.body.querySelector('nav button[aria-label="Local"]')?.textContent).toContain("L");
    expect(chipMark()).toBeNull();
  });

  it("still marks a built-in harness by its name when the engine sends no adapter", async () => {
    const builtin: Profile[] = [{ name: "codex-cli", provider: "acp", is_builtin: true }];
    await open({ profile: "codex-cli", model: "gpt-6.1-terra", effort: "" }, builtin, [row("codex-cli", "gpt-6.1-terra")]);
    expect(railMark("codex-cli")?.getAttribute("src")).toBe(marks.codex);
    expect(chipMark()?.getAttribute("src")).toBe(marks.codex);
  });

  it("draws no mark for a Profile whose adapter the engine does not know, whatever its name", async () => {
    const custom: Profile[] = [{ name: "codex-cli", provider: "acp", acp_adapter: "ACP adapter configured" }];
    await open({ profile: "codex-cli", model: "gpt-6.1-terra", effort: "" }, custom, [row("codex-cli", "gpt-6.1-terra")]);
    expect(railMark("codex-cli")).toBeNull();
    expect(chipMark()).toBeNull();
  });
});
