// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("keeps edits made while an Agent Type restore is pending", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  let resolveRestore!: (value: unknown) => void;
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 2, updated_at: "now", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] };
  const restored = { ...type, description: "Restored", version: 3 };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 2, updated_at: "now" }, { version: 1, updated_at: "earlier" }], count: 2 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    restoreAgentTypeVersion: vi.fn().mockImplementation(() => new Promise((resolve) => { resolveRestore = resolve; })),
  };
  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Reviewer"))?.click());
    await act(async () => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Restore"))?.click());
    const description = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Description"]');
    if (!description) throw new Error("Missing Description field");
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(description, "Edit made during restore");
      description.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(description.value).toBe("Edit made during restore");
    resolveRestore(restored);
    await act(async () => {});
    expect(host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Description"]')?.value).toBe("Edit made during restore");
  } finally { await act(async () => root.unmount()); }
});
