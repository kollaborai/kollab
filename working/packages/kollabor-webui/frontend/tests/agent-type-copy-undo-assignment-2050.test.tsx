// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("restores the prior assignment when Undo reverses a copy save", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const one = { slug: "one", name: "One", description: "", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const two = { ...one, slug: "two", name: "Two" };
  const copy = { ...two, slug: "two-copy" };
  const assignments: Array<{ type: string | null }> = [];
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...one, agents: 1 }, { ...two, agents: 0 }], count: 2 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: one.slug }),
    getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === one.slug ? one : two),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    createAgentType: vi.fn().mockResolvedValue(copy),
    updateAgentDefinition: vi.fn().mockImplementation(async (_agent: string, body: { type: string | null }) => {
      assignments.push(body);
      return body;
    }),
  };
  const click = async (label: string) => {
    const button = [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
    if (!button) throw new Error(`Missing ${label}`);
    await act(async () => button.click());
  };

  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await click("Two");
    await click("Save Agent Type");
    await click("Create a New Agent Type");
    await click("Undo");

    expect(assignments.at(-1)?.type).toBe(one.slug);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
