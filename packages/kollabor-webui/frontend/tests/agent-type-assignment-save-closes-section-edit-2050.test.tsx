// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("closes an open section editor after an Agent Settings type save (#2050)", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const type = {
    slug: "reviewer", name: "Reviewer", description: "", version: 1, updated_at: "now",
    section_order: ["role"], enabled_sections: ["role"], tools: ["*"], skills: [],
    sections: [{ id: "role", title: "Role", text: "Old", provider_variants: [] }],
  };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 1 }], count: 1 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", tools: null, skills: [], layer: "project", type: "reviewer", type_missing: false }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue({ ...type, version: 2 }),
  };
  const click = async (label: string) => {
    const button = [...host.querySelectorAll("button"), ...document.querySelectorAll("button")]
      .find((item) => item.textContent?.includes(label) || item.getAttribute("aria-label") === label);
    if (!button) throw new Error(`Missing ${label}`);
    await act(async () => button.click());
  };
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await act(async () => {});
    await click("Edit Role");
    await click("Save Agent Type");
    await click("Apply To All 1 Agents");
    expect(api.updateAgentType).toHaveBeenCalledTimes(1);
    expect(host.querySelector('textarea[aria-label="Edit Role"]')).toBeNull();
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
