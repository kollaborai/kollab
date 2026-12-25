// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

it("ignores a second restore while the first restore is pending", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  let resolveFirst!: (value: unknown) => void;
  const current = {
    slug: "reviewer", name: "Reviewer", description: "", version: 2, updated_at: "now",
    section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [],
  };
  const restored = { ...current, version: 3 };
  const api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...current, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(current),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 2, updated_at: "now" }, { version: 1, updated_at: "earlier" }], count: 2 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
    restoreAgentTypeVersion: vi.fn()
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockRejectedValueOnce(Object.assign(new Error("stale"), { status: 409 })),
  };

  try {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    const type = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Reviewer"));
    if (!type) throw new Error("Missing Reviewer type button");
    await act(async () => type.click());
    const restore = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Restore"));
    if (!restore) throw new Error("Missing Restore button");
    await act(async () => { restore.click(); restore.click(); });
    resolveFirst(restored);
    await act(async () => {});

    expect(host.textContent).not.toContain("This type changed elsewhere");
    expect(api.restoreAgentTypeVersion).toHaveBeenCalledOnce();
  } finally {
    await act(async () => root.unmount());
  }
});
