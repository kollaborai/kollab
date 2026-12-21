// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

it("keeps a newer assignment toast when an older Undo resolves", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const one = { slug: "one", name: "One", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const two = { ...one, slug: "two", name: "Two" };
  let resolveRestore!: (value: typeof one) => void;
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...one, agents: 1 }, { ...two, agents: 0 }], count: 2 }),
    getAgentDefinition: vi.fn().mockResolvedValue({ name: "coder", layer: "project", type: one.slug }),
    getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === one.slug ? one : two),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockResolvedValue({ ...one, name: "Saved", version: 2 }),
    updateAgentDefinition: vi.fn().mockResolvedValue({ type: two.slug }),
    restoreAgentTypeVersion: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveRestore = resolve; })),
  };
  const click = async (label: string) => {
    const button = [...document.querySelectorAll("button")].find((item) => item.textContent?.includes(label));
    if (!button) throw new Error(`Missing ${label}`);
    await act(async () => button.click());
  };

  try {
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" workspace="/work" />));
    await click("Save Agent Type");
    await click("Apply To All 1 Agent");
    await click("Undo");
    await click("Two");
    await click("Use For coder");
    expect(host.textContent).toContain("Using Two For coder");

    await act(async () => { resolveRestore({ ...one, version: 3 }); });

    expect(host.textContent).toContain("Using Two For coder");
    expect([...document.querySelectorAll("button")].some((button) => button.textContent === "Undo")).toBe(true);
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
