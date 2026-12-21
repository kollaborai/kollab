// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

const role = (slug: string, name: string) => ({ slug, name, description: "", version: 1, updated_at: "2026-01-01", agents: 1, tools: ["*"], skills: [], sections: [], section_order: [], enabled_sections: [] });
const restaurant = role("restaurant-manager", "Restaurant Manager");
const kitchen = role("kitchen-manager", "Kitchen Manager");
const entry = { name: "freeman", display_name: "Freeman", roster: "my-agents", agent: restaurant.slug, active: true };
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;
const rows = () => [...host.querySelectorAll('[data-testid="agent-type-choice"]')];
const buttonNamed = (text: string) => [...host.querySelectorAll("button")].find((b) => b.textContent?.trim().startsWith(text));
const click = async (el: Element | undefined) => { expect(el).toBeTruthy(); await act(async () => (el as HTMLElement).click()); };
const narrowScreen = (narrow: boolean) => {
  window.matchMedia = ((query: string) => ({ matches: narrow && query.includes("max-width"), media: query, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
};
async function render() {
  await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent={restaurant.slug} agentName="Freeman" workspace="/work" agentEntry={entry} />));
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = { listAgentTypes: vi.fn().mockResolvedValue({ types: [restaurant, kitchen], count: 2 }), getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === kitchen.slug ? kitchen : restaurant), getAgentDefinition: vi.fn().mockResolvedValue({ name: restaurant.slug, type: null, layer: "bundled" }), listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }), listProfiles: vi.fn().mockResolvedValue({ profiles: [] }), saveMyAgent: vi.fn().mockImplementation(async (name: string, body: object) => ({ name, ...body, ref: `my-agents/${name}` })) };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

describe("Agent Type tab below 1024 px #3142", () => {
  it("opens on the current type with its actions, not under the whole list", async () => {
    narrowScreen(true);
    await render();
    expect(rows()).toHaveLength(0);
    expect(host.textContent).toContain("Edit Agent Type");
    expect(host.querySelector("h2")?.textContent).toContain("Current For Freeman");
    expect(buttonNamed("Save Agent Type")).toBeTruthy();
    expect(buttonNamed("All Agent Types")).toBeTruthy();
  });

  it("shows the list from All Agent Types and opens a picked type with Use For", async () => {
    narrowScreen(true);
    await render();
    await click(buttonNamed("All Agent Types"));
    expect(rows()).toHaveLength(2);
    expect(host.textContent).not.toContain("Edit Agent Type");
    await click(rows().find((e) => e.textContent?.includes("Kitchen Manager")));
    expect(rows()).toHaveLength(0);
    expect(buttonNamed("Use For Freeman")).toBeTruthy();
  });

  it("keeps the list beside the editor on wide screens", async () => {
    narrowScreen(false);
    await render();
    expect(rows()).toHaveLength(2);
    expect(host.textContent).toContain("Edit Agent Type");
    expect(buttonNamed("All Agent Types")).toBeFalsy();
  });
});
