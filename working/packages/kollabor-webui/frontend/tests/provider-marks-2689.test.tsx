// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";
import { ProviderMark, marks } from "../src/components/icons/ProviderMark";
import { ProviderMark as SetupMark } from "../src/components/shell/CliBadge";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.body.innerHTML = "";
});

const draw = async (node: ReactNode) => {
  await act(async () => root.render(node));
  return host.querySelector("img");
};
const markFor = (brand: string) => (marks as Record<string, string>)[brand];

describe("brand marks for ChatGPT, OpenAI API, OpenRouter, Azure OpenAI and OpenCode (#2689)", () => {
  it.each([
    ["openai", "openai"],
    ["openai_responses", "openai"],
    ["openrouter", "openrouter"],
    ["azure", "azure"],
    ["azure_openai", "azure"],
    ["opencode", "opencode"],
  ])("draws the %s key with the %s mark", async (id, brand) => {
    const img = await draw(<ProviderMark id={id} />);
    expect(img).not.toBeNull();
    expect(markFor(brand)).toBeTruthy();
    expect(img!.getAttribute("src")).toBe(markFor(brand));
  });

  it("inverts the black-only marks in the dark theme and leaves color marks alone", async () => {
    expect((await draw(<ProviderMark id="openai" />))?.className).toContain("dark:invert");
    expect((await draw(<ProviderMark id="opencode" />))?.className).toContain("dark:invert");
    expect((await draw(<ProviderMark id="azure_openai" />))?.className).not.toContain("dark:invert");
    expect((await draw(<ProviderMark id="codex" />))?.className).not.toContain("dark:invert");
  });

  it("shows the OpenAI mark for the ChatGPT Profile in the model picker's rail and chip", async () => {
    window.matchMedia = (() => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} })) as unknown as typeof window.matchMedia;
    Element.prototype.scrollIntoView = () => {};
    const choice = { profile: "openai-oauth", provider: "openai_responses", model: "gpt-6-luna", effort: "" };
    const api = { listModelChoices: vi.fn(async () => ({ choices: [choice] })) } as unknown as EngineApi;
    await act(async () => {
      root.render(<ModelPicker api={api} profiles={[{ name: "openai-oauth", provider: "openai_responses" }]} value={choice} onPick={() => {}} />);
    });
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click());
    expect(host.querySelector('button[aria-label="Model"] img')?.getAttribute("src")).toBe(markFor("openai"));
    expect(host.querySelector('button[aria-label="Model"]')?.textContent).toContain("ChatGPT");
    expect(document.body.querySelector('nav button[aria-label="ChatGPT"] img')?.getAttribute("src")).toBe(markFor("openai"));
    expect(document.body.querySelector('nav button[aria-label="ChatGPT"]')?.title).toBe("ChatGPT");
  });

  it("uses the same marks for provider choices in Setup, and none for a local server", async () => {
    for (const [label, brand] of [["OpenAI", "openai"], ["OpenRouter", "openrouter"], ["Azure OpenAI", "azure"]]) {
      const img = await draw(<SetupMark label={label} on />);
      expect(img, label).not.toBeNull();
      expect(img!.getAttribute("src"), label).toBe(markFor(brand));
    }
    expect(await draw(<SetupMark label="Local (OpenAI-compatible)" on />)).toBeNull();
  });
});
