// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "../src/api";
import { ModelPicker } from "../src/components/shell/ModelPicker";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  window.matchMedia = (() => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} })) as unknown as typeof window.matchMedia;
  Element.prototype.scrollIntoView = () => {};
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  document.body.innerHTML = "";
});

describe("ChatGPT model picker label search (#2653)", () => {
  it("keeps the ChatGPT model visible when searching by its displayed profile label", async () => {
    const choice = { profile: "openai-oauth", provider: "openai_responses", model: "gpt-6-luna", effort: "" };
    const api = { listModelChoices: vi.fn(async () => ({ choices: [choice] })) } as unknown as EngineApi;
    await act(async () => root.render(
      <ModelPicker api={api} profiles={[{ name: "openai-oauth", provider: "openai_responses" }]} value={choice} onPick={() => {}} />,
    ));
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Model"]')!.click());
    const search = document.body.querySelector<HTMLInputElement>('input[aria-label="Search models"]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(search, "ChatGPT");
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const options = document.body.querySelectorAll('[role="option"]');
    expect(options.length).toBeGreaterThan(0);
    expect(options[0].textContent).toContain("gpt-6-luna");
  });
});
