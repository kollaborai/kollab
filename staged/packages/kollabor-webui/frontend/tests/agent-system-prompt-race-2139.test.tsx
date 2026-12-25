// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import type { AgentDefinition, AgentType, EngineApi } from "@/api";
import { AgentSystemPrompt } from "@/components/panels/AgentSystemPrompt";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
const definition = (name: string, type: string | null = null): AgentDefinition => ({
  name, system_prompt: `prompt ${name}`, description: null, tools: null, skills: [],
  layer: "project", type, sections: null, effective_sections: [], type_missing: false,
});
const agentType = (slug: string): AgentType => ({
  slug, name: `${slug} title`, description: "", version: 1, updated_at: "2026-01-01T00:00:00Z",
  section_order: [slug], enabled_sections: [slug], tools: ["*"], skills: [],
  sections: [{ id: slug, title: `${slug} title`, text: `text ${slug}`, provider_variants: [] }],
});

it("keeps the active agent prompt when an older definition request finishes last", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const first = deferred<AgentDefinition>();
  const second = deferred<AgentDefinition>();
  const api = {
    listAgentBundles: vi.fn().mockResolvedValue({ bundles: [] }),
    getAgentDefinition: vi.fn((name: string) => name === "a" ? first.promise : second.promise),
  } as unknown as EngineApi;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const render = (agent: string) => act(async () => {
    root.render(<AgentSystemPrompt api={api} agent={agent} workspace="/work" onAgentTypeTab={() => {}} />);
  });

  await render("a");
  await render("b");
  await act(async () => { second.resolve(definition("b")); await second.promise; });
  expect(host.querySelector<HTMLTextAreaElement>('[aria-label="Role Prompt"]')?.value).toBe("prompt b");
  await act(async () => { first.resolve(definition("a")); await first.promise; });
  expect(host.querySelector<HTMLTextAreaElement>('[aria-label="Role Prompt"]')?.value).toBe("prompt b");
  await act(async () => root.unmount());
  host.remove();
});

it("keeps the active agent type when an older section save finishes last", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const first = deferred<AgentDefinition>();
  const second = deferred<AgentDefinition>();
  const oldSave = deferred<AgentType>();
  const api = {
    listAgentBundles: vi.fn().mockResolvedValue({ bundles: [] }),
    getAgentDefinition: vi.fn((name: string) => name === "a" ? first.promise : second.promise),
    getAgentType: vi.fn((slug: string) => Promise.resolve(agentType(slug))),
    updateAgentType: vi.fn(() => oldSave.promise),
  } as unknown as EngineApi;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const render = (agent: string) => act(async () => {
    root.render(<AgentSystemPrompt api={api} agent={agent} workspace="/work" onAgentTypeTab={() => {}} />);
  });

  await render("a");
  await act(async () => { first.resolve(definition("a", "a-type")); await first.promise; });
  const click = async (name: string) => {
    const button = [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((item) => item.getAttribute("aria-label") === name || item.textContent === name);
    if (!button) throw new Error(`Missing button ${name}`);
    await act(async () => button.click());
  };
  await click("Edit a-type title");
  const input = host.querySelector<HTMLTextAreaElement>('[aria-label="Edit a-type title"]');
  if (!input) throw new Error("Missing section editor");
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")?.set?.call(input, "edited a section");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click("Save Section");

  await render("b");
  await act(async () => { second.resolve(definition("b", "b-type")); await second.promise; });
  expect(host.textContent).toContain("text b-type");
  await act(async () => { oldSave.resolve(agentType("a-type")); await oldSave.promise; });
  expect(host.textContent).toContain("text b-type");
  expect(host.textContent).not.toContain("text a-type");
  await act(async () => root.unmount());
  host.remove();
});
