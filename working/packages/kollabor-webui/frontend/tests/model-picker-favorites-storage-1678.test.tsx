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

test("starring a model survives unavailable storage", async () => {
  const profiles: Profile[] = [{ name: "OpenAI", provider: "openai", model: "gpt-6-luna", effort: "medium" }];
  const choice: ModelChoice = { profile: "OpenAI", provider: "openai", model: "gpt-6-luna", effort: "medium" };
  const api = { listModelChoices: vi.fn(async () => ({ choices: [choice] })) } as unknown as EngineApi;
  const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("Storage is unavailable", "QuotaExceededError");
  });

  try {
    await act(async () => {
      root.render(<ModelPicker api={api} profiles={profiles} value={choice} onPick={() => {}} />);
    });
    await act(async () => {
      host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    const star = document.body.querySelector<HTMLButtonElement>('button[aria-label^="Add gpt-6-luna"]');
    expect(star).toBeTruthy();
    await act(async () => {
      star!.click();
    });
    expect(document.body.querySelector('button[aria-label^="Remove gpt-6-luna"]')?.getAttribute("aria-pressed")).toBe("true");
  } finally {
    setItem.mockRestore();
  }
});
