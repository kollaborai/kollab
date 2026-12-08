// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("preserves a newer draft typed while save is pending", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"); document.body.append(host); const root = createRoot(host);
  const type = { slug: "reviewer", name: "Reviewer", description: "", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  let resolveSave!: (value: typeof type) => void;
  const api = { listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 1 }], count: 1 }), getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: type.slug }), getAgentType: vi.fn().mockResolvedValue(type), listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }), updateAgentType: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveSave = resolve; })) };
  const button = (label: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
  const change = async (value: string) => { const input = host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')!; await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true })); }); };
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await change("Queued Name");
    await act(async () => button("Save Agent Type")?.click());
    if (!button("Apply To All 1 Agents")) throw new Error(`No apply button: ${document.body.textContent}`); await act(async () => button("Apply To All 1 Agents")?.click()); if (!api.updateAgentType.mock.calls.length) throw new Error(`Save was not started: ${document.body.textContent}`);
    await change("Typed During Save");
    await act(async () => { resolveSave({ ...type, name: "Queued Name", version: 2 }); });
    expect(host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')?.value).toBe("Typed During Save");
  } finally { await act(async () => root.unmount()); host.remove(); }
});
