// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("closes an open section editor after Save Agent Type (#2050)", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const section = { id: "role", title: "Role", text: "Old text", provider_variants: [] };
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 2, updated_at: "now", section_order: ["role"], enabled_sections: ["role"], tools: ["*"], skills: [], sections: [section] };
  const saved = { ...type, version: 3 };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 2, updated_at: "now" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue(saved),
  };
  const button = (label: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(label) || b.getAttribute("aria-label") === label);
  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => button("Reviewer")?.click());
    await act(async () => button("Edit Role")?.click());
    expect(host.querySelector('textarea[aria-label="Edit Role"]')).not.toBeNull();
    await act(async () => button("Save Agent Type")?.click());
    expect(api.updateAgentType).toHaveBeenCalledTimes(1);
    expect(host.querySelector('textarea[aria-label="Edit Role"]')).toBeNull();
  } finally { await act(async () => root.unmount()); }
});
