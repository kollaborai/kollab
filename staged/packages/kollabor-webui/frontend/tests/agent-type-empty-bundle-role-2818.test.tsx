// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

it("explains an empty shared type store and shows the bundled agent role", async () => {
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    getAgentDefinition: vi.fn().mockResolvedValue({
      name: "koordinator", system_prompt: "", description: null, tools: null,
      skills: [], layer: "bundled", type: null,
    }),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
  };

  await act(async () => root.render(
    <AgentTypeAssignment api={api as unknown as EngineApi} agent="koordinator" workspace="/work" />,
  ));

  expect(host.textContent).toContain("Bundled Role");
  expect(host.textContent).toContain("koordinator");
  expect(host.textContent).toContain("copied into a shared type");
  expect(host.textContent).not.toContain("0 Shared Types");
});
