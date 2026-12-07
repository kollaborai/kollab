// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("loads version history immediately after creating an Agent Type", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    createAgentType: vi.fn().mockResolvedValue({
      slug: "fresh", name: "Fresh", description: "", version: 1, updated_at: "now",
      section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [],
    }),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 1, updated_at: "now" }], count: 1 }),
  };

  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => {
      const button = [...host.querySelectorAll("button")].find((item) => item.textContent?.includes("New Agent Type"));
      if (!button) throw new Error("Missing New Agent Type button");
      button.click();
    });
    await act(async () => {
      const button = [...host.querySelectorAll("button")].find((item) => item.textContent?.includes("Save Agent Type"));
      if (!button) throw new Error("Missing Save Agent Type button");
      button.click();
    });

    expect(api.listAgentTypeVersions).toHaveBeenCalledWith("fresh");
    expect(host.textContent).toContain("Version 1 · Current");
  } finally {
    await act(async () => root.unmount());
  }
});
