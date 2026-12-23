// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

const type = {
  slug: "reviewer", name: "Reviewer", description: "Reviews changes", version: 1,
  updated_at: "2026-01-01T00:00:00Z", section_order: [], enabled_sections: [],
  tools: ["*"], skills: [], sections: [],
};

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  vi.restoreAllMocks();
});

it("shows the assigned Agent Type's usage count in the shared list", async () => {
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 2 }], count: 1 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", tools: null, skills: [], layer: "project", type: type.slug }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
  };
  await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));

  const assignedChoice = host.querySelector<HTMLElement>('[data-testid="agent-type-choice"]');
  expect(assignedChoice?.textContent).toContain("2 Agents");
  expect(assignedChoice?.textContent).toContain("Assigned To coder");
});
