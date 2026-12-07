// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("loads available catalogs when creating a blank Agent Type (#2050)", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const type = { slug: "new-type", name: "New Agent Type", description: "", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", tools: null, skills: [], layer: "project", type: null }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listTools: vi.fn().mockResolvedValue({ tools: [{ name: "shell", description: "Shell" }] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [{ name: "review", description: "Review" }] }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [{ provider: "openai" }] }),
    createAgentType: vi.fn().mockResolvedValue(type),
    updateAgentDefinition: vi.fn().mockResolvedValue({ type: "new-type" }),
  };
  const click = async (label: string) => {
    const button = [...host.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
    if (!button) throw new Error(`Missing ${label}`);
    await act(async () => button.click());
  };
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await click("Create Agent Type");
    expect(api.listTools).toHaveBeenCalledTimes(1);
    expect(api.listSkills).toHaveBeenCalledTimes(1);
    expect(host.textContent).toContain("openai");
    await click("Selected Tools");
    expect(host.textContent).toContain("shell");
    expect(host.textContent).toContain("review");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
