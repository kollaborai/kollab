// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Session } from "@/api";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "@/components/panels/PanelHost";

const agentType = {
  slug: "reviewer",
  name: "Reviewer",
  description: "Reviews changes",
  version: 2,
  updated_at: "2026-01-01T00:00:00Z",
  section_order: ["role"],
  enabled_sections: ["role"],
  tools: ["*"],
  skills: [],
  sections: [{ id: "role", title: "Role", text: "Review carefully", provider_variants: [] }],
};

let host: HTMLDivElement;
let root: Root;

function createApi(assignedAgents = 2) {
  return {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...agentType, agents: assignedAgents }], count: 1 }),
    getAgentDefinition: vi.fn().mockResolvedValue({
      name: "devbox", system_prompt: "", description: null, tools: null, skills: [], layer: "project",
      type: agentType.slug, sections: null, effective_sections: ["role"], type_missing: false,
    }),
    getAgentType: vi.fn().mockResolvedValue(agentType),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [], count: 0 }),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
    updateAgentDefinition: vi.fn(),
    createAgentType: vi.fn(),
    updateAgentType: vi.fn(),
    restoreAgentTypeVersion: vi.fn(),
  };
}

async function render(api = createApi()) {
  await act(async () => {
    root.render(
      <PanelHost
        api={api as unknown as EngineApi}
        session={{
          session_id: "agent-type-names",
          identity: "devbox",
          agent: "devbox",
          workspace: "/work",
        } as Session}
        profiles={[]}
        open
        onOpenChange={() => {}}
        tab="session"
        onTabChange={() => {}}
        intent={null}
        onChanged={() => {}}
        onSessionUpdated={() => {}}
        mode="agent"
        agentTab="agent-type"
        onAgentTabChange={() => {}}
      />,
    );
  });
  await act(async () => {});
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Agent Type names in Settings (#2050)", () => {
  it("uses the title-cased identity in the caption, assignment, and save copy", async () => {
    await render();
    expect(document.body.textContent).toContain("For Devbox");
    expect(document.body.textContent).toContain("Assigned To Devbox");

    const save = [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent?.trim() === "Save Agent Type");
    expect(save).toBeTruthy();
    await act(async () => save!.click());
    expect(document.body.textContent).toContain("Only Devbox changes.");
  });

  it("uses singular wording for one assigned agent", async () => {
    await render(createApi(1));
    const save = [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent?.trim() === "Save Agent Type");
    expect(save).toBeTruthy();
    await act(async () => save!.click());

    const applyToAll = [...document.querySelectorAll<HTMLButtonElement>("button")]
      .find((button) => button.textContent?.trim().startsWith("Apply To All 1 Agent"));
    expect(applyToAll?.querySelector("span")?.textContent?.trim()).toBe("Apply To All 1 Agent");
  });
});
