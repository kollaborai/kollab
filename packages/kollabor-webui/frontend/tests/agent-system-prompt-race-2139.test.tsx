// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import type { AgentDefinition, EngineApi } from "@/api";
import { AgentSystemPrompt } from "@/components/panels/AgentSystemPrompt";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
const definition = (name: string): AgentDefinition => ({
  name, system_prompt: `prompt ${name}`, description: null, tools: null, skills: [],
  layer: "project", type: null, sections: null, effective_sections: [], type_missing: false,
});

it("keeps the active agent prompt when an older definition request finishes last", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const first = deferred<AgentDefinition>();
  const second = deferred<AgentDefinition>();
  const api = {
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
