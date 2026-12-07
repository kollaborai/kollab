// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("shows restored values after undoing an apply-to-all save (#2050)", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const oldType = {
    slug: "reviewer", name: "Reviewer", description: "Before", version: 1,
    updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [],
  };
  const savedType = { ...oldType, name: "Saved Name", version: 2 };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...oldType, agents: 1 }], count: 1 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", tools: null, skills: [], layer: "project", type: oldType.slug }),
    getAgentType: vi.fn().mockResolvedValue(oldType),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue(savedType),
    restoreAgentTypeVersion: vi.fn().mockResolvedValue({ ...oldType, version: 3 }),
  };
  const click = async (label: string) => {
    const button = [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
    if (!button) throw new Error(`Missing button ${label}`);
    await act(async () => button.click());
  };
  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await act(async () => {});
    const input = host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]');
    if (!input) throw new Error("Missing type name input");
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, "Saved Name");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await click("Save Agent Type");
    await click("Apply To All 1 Agents");
    await click("Undo");

    expect(host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')?.value).toBe("Reviewer");
    expect(host.querySelector('[data-testid="agent-type-choice"]')?.textContent).toContain("Reviewer");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
