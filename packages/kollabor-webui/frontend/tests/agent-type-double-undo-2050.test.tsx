// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("submits only one restore when Undo is clicked repeatedly while pending", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const saved = { ...type, name: "Saved", version: 2 };
  let resolveRestore!: (value: typeof type) => void;
  const restore = new Promise<typeof type>((resolve) => { resolveRestore = resolve; });
  const api = { listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 1 }], count: 1 }), getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: type.slug }), getAgentType: vi.fn().mockResolvedValue(type), listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }), updateAgentType: vi.fn().mockResolvedValue(saved), restoreAgentTypeVersion: vi.fn().mockReturnValue(restore) };
  const button = (label: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
  const change = async (value: string) => { const input = host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')!; await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true })); }); };
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await change("Saved");
    await act(async () => button("Save Agent Type")?.click());
    await act(async () => button("Apply To All 1 Agents")?.click());
    await act(async () => { button("Undo")?.click(); button("Undo")?.click(); });
    expect(api.restoreAgentTypeVersion).toHaveBeenCalledTimes(1);
    await act(async () => { resolveRestore({ ...type, version: 3 }); });
  } finally { await act(async () => root.unmount()); host.remove(); }
});
