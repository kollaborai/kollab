// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("keeps the newly selected type when a pending undo resolves", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  const first = { slug: "one", name: "One", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const second = { ...first, slug: "two", name: "Two" };
  let resolveRestore!: (value: typeof first) => void;
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...first, agents: 1 }, { ...second, agents: 0 }], count: 2 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: first.slug }),
    getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === first.slug ? first : second),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue({ ...first, name: "Saved", version: 2 }),
    restoreAgentTypeVersion: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveRestore = resolve; })),
  };
  const button = (label: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));

  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await act(async () => { button("Save Agent Type")?.click(); });
    await act(async () => { button("Apply To All 1 Agents")?.click(); });
    await act(async () => { button("Undo")?.click(); });
    await act(async () => { button("Two")?.click(); });
    expect(host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')?.value).toBe("Two");

    await act(async () => { resolveRestore({ ...first, version: 3 }); });

    expect(host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')?.value).toBe("Two");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
