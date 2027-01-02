// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

vi.setConfig({ testTimeout: 60_000, hookTimeout: 60_000 }); // they only end a hang
const type = (slug: string, name: string) => ({
  slug, name, description: `What a ${name} does`, version: 1, updated_at: "2026-01-01T00:00:00Z",
  section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [],
});
const types = [type("coder", "Coder"), type("reviewer", "Reviewer"), type("writer", "Writer")];

let host: HTMLDivElement;
let root: Root;
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView = () => {};
  Element.prototype.hasPointerCapture = () => false;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const api = {
    listAgentTypes: vi.fn(async () => ({ types: types.map((item, agents) => ({ ...item, agents })), count: types.length })),
    getAgentDefinition: vi.fn(async () => ({ name: "lapis", tools: null, skills: [], layer: "project", type: "reviewer" })),
    getAgentType: vi.fn(async (slug: string) => types.find((item) => item.slug === slug)),
    listTools: vi.fn(async () => ({ tools: [] })),
    listSkills: vi.fn(async () => ({ skills: [] })),
  } as unknown as EngineApi;
  await act(async () => root.render(<AgentTypeAssignment api={api} agent="lapis" agentName="Lapis" workspace="/work" />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

const picker = () => host.querySelector<HTMLElement>('[role="combobox"][aria-label="Agent Type"]')!;
const edited = () => host.querySelector<HTMLInputElement>("fieldset input")!.value;

it("picks a type from one line where the list and the editor do not fit side by side (#3142)", async () => {
  expect(picker().textContent).toContain("Reviewer");
  expect(picker().closest(".lg\\:hidden")).not.toBeNull();
  // The list is for the wide layout only, so the editor follows the picker on a phone and a tablet.
  for (const choice of host.querySelectorAll('[data-testid="agent-type-choice"]')) expect(choice.closest(".max-lg\\:hidden")).not.toBeNull();
  expect(edited()).toBe("Reviewer");

  await act(async () => picker().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
  const options = [...document.querySelectorAll<HTMLElement>('[role="option"]')];
  expect(options.map((option) => option.textContent)).toEqual(["Coder", "Reviewer · Assigned To Lapis", "Writer"]);
  await act(async () => options[2]!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));

  expect(picker().textContent).toContain("Writer");
  expect(edited()).toBe("Writer");
});

it("names no type while a new one is made", async () => {
  await act(async () => [...host.querySelectorAll("button")].find((item) => item.textContent === "New Agent Type")!.click());
  expect(picker().textContent).toBe("Choose a Type");
});
