// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("keeps a section edit typed while an Agent Type restore is pending (#2050)", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  let resolveRestore!: (value: unknown) => void;
  const section = { id: "role", title: "Role", text: "Old text", provider_variants: [] };
  const type = { slug: "reviewer", name: "Reviewer", description: "Before", version: 2, updated_at: "now", section_order: ["role"], enabled_sections: ["role"], tools: ["*"], skills: [], sections: [section] };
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
  const button = (label: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.includes(label) || b.getAttribute("aria-label") === label);
  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await act(async () => button("Reviewer")?.click());
    await act(async () => button("Restore")?.click());
    await act(async () => button("Edit Role")?.click());
    const editor = host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Edit Role"]');
    if (!editor) throw new Error("Missing section editor");
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(editor, "Typed during restore");
      editor.dispatchEvent(new Event("input", { bubbles: true }));
    });
    resolveRestore(restored);
    await act(async () => {});
    expect(host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Edit Role"]')?.value).toBe("Typed during restore");
    expect(host.querySelector<HTMLTextAreaElement>('textarea[aria-label="Description"]')?.value).toBe("Before");
  } finally { await act(async () => root.unmount()); }
});
