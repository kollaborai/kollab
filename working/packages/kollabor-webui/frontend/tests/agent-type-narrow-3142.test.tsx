// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("keeps a long type list bounded before the editor and permits selecting another type", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const types = Array.from({ length: 26 }, (_, i) => ({ slug: `type-${i}`, name: `Type ${i}`, agents: i }));
  const getAgentType = vi.fn(async (slug: string) => ({ ...types.find((item) => item.slug === slug)!, description: "", version: 1, updated_at: "", section_order: [], enabled_sections: [], tools: [], skills: [], sections: [] }));
  const api = {
    listAgentTypes: async () => ({ types, count: types.length }),
    getAgentDefinition: async () => ({ name: "coder", type: "type-0", type_missing: false }),
    getAgentType, listTools: async () => ({ tools: [] }), listSkills: async () => ({ skills: [] }),
  } as unknown as EngineApi;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api} agent="coder" workspace="/work" />));
    const rows = host.querySelectorAll<HTMLButtonElement>('[data-testid="agent-type-choice"]');
    expect(rows).toHaveLength(26);
    const list = rows[0].parentElement!;
    expect(list.classList.contains("max-h-40")).toBe(true);
    expect(list.classList.contains("overflow-y-auto")).toBe(true);
    expect(list.classList.contains("lg:max-h-none")).toBe(true);
    await act(async () => rows[25].click());
    expect(getAgentType).toHaveBeenCalledWith("type-25", "/work");
    expect(host.textContent).toContain("Used By 25 Agents");
    expect(host.textContent).toContain("Use For coder");
    expect(host.textContent).toContain("Save Agent Type");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
