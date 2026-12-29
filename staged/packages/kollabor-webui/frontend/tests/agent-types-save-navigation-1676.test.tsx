// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("stays on the list when the user leaves during a pending save", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"); const root = createRoot(host);
  let resolveSave!: (value: unknown) => void;
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 1, updated_at: "now" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }), listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveSave = resolve; })),
  };
  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Reviewer"))?.click());
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Save Agent Type"))?.click());
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("All Agent Types"))?.click());
    expect(host.textContent).toContain("Reviewer");
    resolveSave({ ...type, version: 2 });
    await act(async () => {});
    expect(host.textContent).not.toContain("Edit Agent Type");
  } finally { await act(async () => root.unmount()); }
});
