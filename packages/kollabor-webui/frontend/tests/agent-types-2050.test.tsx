// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { APP_SETTINGS_TABS, SETTINGS_TABS } from "@/components/panels/panel-model";
import { AgentTypes } from "@/components/panels/AgentTypes";

const section = {
  id: "review-style",
  title: "Review Style",
  text: "Report concrete findings.",
  provider_variants: [{ provider: "ollama", text: "Keep reviews concise." }],
};
const type = {
  slug: "reviewer",
  name: "Reviewer",
  description: "Reviews changes.",
  version: 3,
  updated_at: "2026-12-01T00:00:00Z",
  section_order: ["review-style"],
  enabled_sections: ["review-style"],
  tools: ["*"],
  skills: ["code-review"],
  sections: [section],
};

let host: HTMLDivElement;
let root: Root;
let api: {
  listAgentTypes: ReturnType<typeof vi.fn>;
  createAgentType: ReturnType<typeof vi.fn>;
  getAgentType: ReturnType<typeof vi.fn>;
  updateAgentType: ReturnType<typeof vi.fn>;
  listAgentTypeVersions: ReturnType<typeof vi.fn>;
  restoreAgentTypeVersion: ReturnType<typeof vi.fn>;
  listTools: ReturnType<typeof vi.fn>;
  listSkills: ReturnType<typeof vi.fn>;
  listProfiles: ReturnType<typeof vi.fn>;
};

async function render(propsApi = api) {
  await act(async () => { root.render(<AgentTypes api={propsApi as unknown as EngineApi} />); });
  await act(async () => {});
}
function button(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(name));
}
async function click(name: string) {
  const item = button(name);
  if (!item) throw new Error(`Missing button: ${name}`);
  await act(async () => item.click());
}
async function clickLabel(label: string) {
  const item = host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
  if (!item) throw new Error(`Missing button with aria-label: ${label}`);
  await act(async () => item.click());
}
function input(label: string) {
  const element = host.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[aria-label="${label}"]`);
  if (!element) throw new Error(`Missing input: ${label}`);
  return element;
}
async function change(label: string, value: string) {
  const element = input(label);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(element.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, "value")?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ slug: type.slug, name: type.name, description: type.description, version: type.version, updated_at: type.updated_at, agents: 2 }], count: 1 }),
    createAgentType: vi.fn().mockResolvedValue(type),
    getAgentType: vi.fn().mockResolvedValue(type),
    updateAgentType: vi.fn().mockResolvedValue({ ...type, version: 4 }),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 3, updated_at: type.updated_at }, { version: 2, updated_at: type.updated_at }], count: 2 }),
    restoreAgentTypeVersion: vi.fn().mockResolvedValue({ ...type, version: 4 }),
    listTools: vi.fn().mockResolvedValue({ tools: [{ name: "terminal", description: "Run commands" }, { name: "file-read", description: "Read files" }], count: 2 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [{ name: "code-review", description: "Review code" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.restoreAllMocks(); });

describe("Settings Agent Types area (#1676/#2050)", () => {
  it("is first in app Settings with the approved label, scope, and icon", () => {
    expect(APP_SETTINGS_TABS[0]).toMatchObject({ id: "agent-types", label: "Agent Types", scope: "Reusable defaults for agents in any project" });
    expect(SETTINGS_TABS.find(({ id }) => id === "agent-types")?.icon).toBeTruthy();
  });

  it("lists name, description, and assigned agent count from the route", async () => {
    await render();
    expect(api.listAgentTypes).toHaveBeenCalledOnce();
    expect(host.textContent).toContain("Reviewer");
    expect(host.textContent).toContain("Reviews changes.");
    expect(host.textContent).toContain("2 Agents");
  });

  it("shows a text empty state when no skills are installed", async () => {
    api.listSkills.mockResolvedValue({ skills: [], count: 0 });
    await render();
    await click("Reviewer");

    const skillsHeading = [...host.querySelectorAll("h3")].find((heading) => heading.textContent === "Skills");
    const skillsSection = skillsHeading?.parentElement;
    expect(skillsSection?.textContent).toContain("No skills installed.");
    expect(skillsSection?.querySelector(".flex.flex-col")).toBeNull();
  });

  it("creates a type and opens its editor", async () => {
    await render();
    await click("New Agent Type");
    expect(host.textContent).toContain("Edit Agent Type");
    expect(button("All Agent Types")).toBeTruthy();
    await click("Save Agent Type");
    expect(api.createAgentType).toHaveBeenCalledWith({ name: "New Agent Type", description: "", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] });
  });

  it("lists configured profile providers while creating a type", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [{ name: "main", provider: "openai" }], providers: [] });
    await render();
    await click("New Agent Type");
    await click("Add Section");
    expect(host.textContent).toContain("openai");
  });

  it("saves the whole edited type with the base version", async () => {
    await render();
    await click("Reviewer");
    await clickLabel("Edit Review Style");
    await change("Edit Review Style", "Report only actionable findings.");
    await click("Save Section");
    await click("Save Agent Type");
    expect(api.updateAgentType).toHaveBeenCalledWith("reviewer", {
      name: "Reviewer", description: "Reviews changes.", base_version: 3,
      section_order: ["review-style"], enabled_sections: ["review-style"],
      tools: ["*"], skills: ["code-review"],
      sections: [{ ...section, text: "Report only actionable findings." }],
    });
  });

  it("uses the designed section controls and lists configured and existing providers", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [{ name: "main", provider: "ANTHROPIC" }, { name: "other", provider: "openai" }], providers: [] });
    await render();
    await click("Reviewer");
    expect(host.querySelector('button[aria-label="Edit Review Style"]')).toBeTruthy();
    expect(host.querySelector('button[aria-label="Move Review Style up"]')).toBeTruthy();
    expect(host.querySelector('button[aria-label="Move Review Style down"]')).toBeTruthy();
    expect(host.textContent).not.toContain("Provider Variants");
    expect(host.textContent).toContain("All Providers");
    expect(host.textContent).toContain("anthropic");
    expect(host.textContent).toContain("openai");
    expect(host.textContent).toContain("ollama");
    expect(host.textContent).not.toContain("gemini");
  });

  it("saves an edited body as the selected provider variant", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [{ name: "main", provider: "openai" }], providers: [] });
    await render();
    await click("Reviewer");
    await click("openai");
    await clickLabel("Edit Review Style");
    await change("Edit Review Style", "OpenAI specific review instructions.");
    await click("Save Section");
    await click("Save Agent Type");
    expect(api.updateAgentType.mock.lastCall?.[1].sections[0].provider_variants).toEqual([
      { provider: "ollama", text: "Keep reviews concise." },
      { provider: "openai", text: "OpenAI specific review instructions." },
    ]);
  });

  it("drops an emptied provider variant from the saved type", async () => {
    await render();
    await click("Reviewer");
    await click("ollama");
    await clickLabel("Edit Review Style");
    await change("Edit Review Style", "");
    await click("Save Section");
    await click("Save Agent Type");
    expect(api.updateAgentType.mock.lastCall?.[1].sections[0].provider_variants).toEqual([]);
  });

  it("uses singular agent and version counts", async () => {
    api.listAgentTypes.mockResolvedValueOnce({ types: [{ slug: type.slug, name: type.name, description: type.description, version: type.version, updated_at: type.updated_at, agents: 1 }], count: 1 });
    api.listAgentTypeVersions.mockResolvedValueOnce({ versions: [{ version: 3, updated_at: type.updated_at }], count: 1 });
    await render();
    expect(host.textContent).toContain("1 Agent");
    expect(host.textContent).not.toContain("1 Agents");
    await click("Reviewer");
    expect(host.textContent).toContain("Used By 1 Agent");
    expect(host.textContent).toContain("1 version");
    expect(host.textContent).not.toContain("1 versions");
  });

  it("saves all tools as a wildcard and a selected tool list as chosen", async () => {
    await render();
    await click("Reviewer");
    await click("Selected Tools");
    await click("file-read");
    await click("Save Agent Type");
    expect(api.updateAgentType.mock.lastCall?.[1].tools).toEqual(["terminal"]);
    await click("All Tools");
    await click("Save Agent Type");
    expect(api.updateAgentType.mock.lastCall?.[1].tools).toEqual(["*"]);
  });

  it("loads version history and restores with the current base version", async () => {
    await render();
    await click("Reviewer");
    expect(api.listAgentTypeVersions).toHaveBeenCalledWith("reviewer");
    expect(host.textContent).toContain("Version 2");
    await click("Restore");
    expect(api.restoreAgentTypeVersion).toHaveBeenCalledWith("reviewer", 2, { base_version: 3 });
  });

  it("keeps edits after a stale save and offers reload", async () => {
    api.updateAgentType.mockRejectedValueOnce(Object.assign(new Error("stale"), { status: 409 }));
    await render();
    await click("Reviewer");
    await change("Description", "My local description");
    await click("Save Agent Type");
    expect(host.textContent).toContain("This type changed elsewhere");
    expect(input("Description").value).toBe("My local description");
    expect(button("Reload Type")).toBeTruthy();
  });

  it("retries loading the list after a request error", async () => {
    api.listAgentTypes.mockRejectedValueOnce(new Error("Could not load types"));
    await render();
    const alert = host.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain("Could not load types");
    const retry = button("Try Again");
    expect(retry).toBeTruthy();
    expect(retry?.getAttribute("data-variant")).toBe("outline");
    expect(retry?.getAttribute("data-size")).toBe("sm");
    expect(alert?.nextElementSibling).toBe(retry);

    await click("Try Again");

    expect(api.listAgentTypes).toHaveBeenCalledTimes(2);
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(host.textContent).toContain("Reviewer");
  });
});
