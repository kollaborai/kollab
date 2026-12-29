// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("surfaces a rejected profile load when starting a new agent type", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    listProfiles: vi.fn().mockRejectedValue(new Error("profile request failed")),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
  };

  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    const create = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("New Agent Type"));
    if (!create) throw new Error("Missing New Agent Type button");
    await act(async () => create.click());

    expect(host.querySelector('[role="alert"]')?.textContent).toContain("profile request failed");
  } finally {
    await act(async () => root.unmount());
  }
});

it("surfaces a rejected profile load when opening an existing agent type", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const type = {
    slug: "reviewer", name: "Reviewer", description: "", version: 1, updated_at: "now",
    section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [],
  };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 1, updated_at: "now" }], count: 1 }),
    listProfiles: vi.fn().mockRejectedValue(new Error("profile request failed")),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
  };

  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    const existing = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Reviewer"));
    if (!existing) throw new Error("Missing Reviewer type button");
    await act(async () => existing.click());

    expect(host.querySelector('[role="alert"]')?.textContent).toContain("profile request failed");
  } finally {
    await act(async () => root.unmount());
  }
});
