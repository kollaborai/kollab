// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentTypes, providerLabel } from "@/components/panels/AgentTypes";

let host: HTMLDivElement;
let root: Root;
let api: {
  listAgentTypes: ReturnType<typeof vi.fn>;
  getAgentType: ReturnType<typeof vi.fn>;
  listAgentTypeVersions: ReturnType<typeof vi.fn>;
  listProfiles: ReturnType<typeof vi.fn>;
  listTools: ReturnType<typeof vi.fn>;
  listSkills: ReturnType<typeof vi.fn>;
};

const type = {
  slug: "reviewer", name: "Reviewer", description: "", version: 1, updated_at: "now",
  section_order: ["review-style"], enabled_sections: ["review-style"], tools: ["*"], skills: [],
  sections: [{ id: "review-style", title: "Review Style", text: "Base", provider_variants: [{ provider: "ollama", text: "Local" }] }],
};

async function click(label: string) {
  const button = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(label));
  if (!button) throw new Error(`Missing button: ${label}`);
  await act(async () => button.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 0 }], count: 1 }),
    getAgentType: vi.fn().mockResolvedValue(type),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 1, updated_at: "now" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [] }),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
  };
});

afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.restoreAllMocks(); });

describe("Agent Type provider selection (#1676)", () => {
  it("resets to All Providers when a new type has no previous provider choices", async () => {
    await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
    await click("Reviewer");
    await click(providerLabel("ollama"));
    await click("All Agent Types");
    await click("New Agent Type");

    const allProviders = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent === "All Providers");
    expect(allProviders?.getAttribute("aria-pressed")).toBe("true");
  });
});
