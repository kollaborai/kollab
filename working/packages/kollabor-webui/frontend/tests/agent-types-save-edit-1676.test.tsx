// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("keeps edits made while an Agent Type save is pending", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  let resolveSave!: (value: unknown) => void;
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 1, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 1, updated_at: "now" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentType: vi.fn().mockImplementation((_slug, body) => new Promise((resolve) => { resolveSave = () => resolve({ ...type, ...body, version: 2 }); })),
  };
  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Reviewer"))?.click());
    const description = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Description"]');
    if (!description) throw new Error("Missing Description field");
    await act(async () => [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Save Agent Type"))?.click());
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(description, "Edit made during save");
      description.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(description.value).toBe("Edit made during save");
    resolveSave({});
    await act(async () => {});
    expect(host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Description"]')?.value).toBe("Edit made during save");
  } finally { await act(async () => root.unmount()); }
});
