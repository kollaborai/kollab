// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("keeps the assigned type when an assignment changes during Undo", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  const one = { slug: "one", name: "One", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const two = { ...one, slug: "two", name: "Two" };
  let resolveRestore!: (value: typeof one) => void;
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...one, agents: 1 }, { ...two, agents: 0 }], count: 2 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: "one" }),
    getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === "one" ? one : two),
    listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue({ ...one, name: "Saved", version: 2 }),
    updateAgentDefinition: vi.fn().mockResolvedValue({ type: "two" }),
    restoreAgentTypeVersion: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveRestore = resolve; })),
  };
  const button = (label: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await act(async () => button("Save Agent Type")?.click());
    await act(async () => button("Apply To All 1 Agent")?.click());
    if (!api.updateAgentType.mock.calls.length) throw new Error(`Save did not start: ${host.textContent}`);
    await act(async () => button("Undo")?.click());
    if (!api.restoreAgentTypeVersion.mock.calls.length) throw new Error(`Undo did not start: ${host.textContent}`);
    await act(async () => button("Two")?.click());
    await act(async () => button("Use For coder")?.click());
    await act(async () => { resolveRestore({ ...one, version: 3 }); });
    const rows = [...host.querySelectorAll('[data-testid="agent-type-choice"]')];
    expect(rows.find((row) => row.textContent?.includes("Two"))?.textContent).toContain("Assigned To coder");
  } finally { await act(async () => root.unmount()); host.remove(); }
});
