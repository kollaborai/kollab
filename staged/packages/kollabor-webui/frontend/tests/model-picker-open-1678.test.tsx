// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { EngineApi, ModelChoice, Profile } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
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
});

test("the picker opens on the running choice and its profile", async () => {
  const profiles: Profile[] = [
    { name: "OpenAI", provider: "openai", model: "gpt-6-luna", effort: "medium" },
    { name: "Anthropic", provider: "anthropic", model: "claude-sonnet", effort: "high" },
  ];
  const choices: ModelChoice[] = [
    { profile: "OpenAI", provider: "openai", model: "gpt-6-luna", effort: "medium" },
    { profile: "Anthropic", provider: "anthropic", model: "claude-haiku", effort: "low" },
    { profile: "Anthropic", provider: "anthropic", model: "claude-sonnet", effort: "high" },
  ];
  const api = { listModelChoices: vi.fn(async () => ({ choices })) } as unknown as EngineApi;
  const running = choices[2]!;

  await act(async () => {
    root.render(
      <ModelPicker
        api={api}
        profiles={profiles}
        value={running}
        onPick={() => {}}
      />,
    );
  });
  await act(async () => {
    host.querySelector('button[aria-label="Model"]')!.click();
  });

  const listbox = document.body.querySelector('[role="listbox"][aria-label="Models"]')!;
  const search = document.body.querySelector('[aria-label="Search models"]')!;
  const activeId = search.getAttribute("aria-activedescendant");
  expect(document.body.querySelector('button[aria-label="Anthropic"]')?.getAttribute("aria-pressed")).toBe("true");
  expect(activeId).toBeTruthy();
  expect(document.getElementById(activeId!)?.textContent).toContain("claude-sonnet");
  expect(listbox.querySelectorAll('[role="option"]')).toHaveLength(2);
});
