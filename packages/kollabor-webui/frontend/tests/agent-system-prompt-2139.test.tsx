// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { AgentSystemPrompt } from "@/components/panels/AgentSystemPrompt";

const type = {
  slug: "reviewer", name: "Reviewer", description: "Reviews changes", version: 2,
  updated_at: "2026-01-01T00:00:00Z", section_order: ["role", "checks"], enabled_sections: ["role"],
  tools: ["*"], skills: [], sections: [
    { id: "checks", title: "Checks", text: "Check carefully", provider_variants: [{ provider: "openai", text: "Check with OpenAI" }] },
    { id: "role", title: "Role", text: "Review carefully", provider_variants: [] },
  ],
};
const definition = (extra: Record<string, unknown> = {}) => ({
  name: "coder", system_prompt: "Stored role prompt", description: null, tools: null, skills: [], layer: "project" as const,
  type: type.slug, sections: null, effective_sections: ["role"], type_missing: false, ...extra,
});

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;
let onAgentTypeTab: ReturnType<typeof vi.fn>;

async function render() {
  await act(async () => root.render(<AgentSystemPrompt api={api as unknown as EngineApi} agent="coder" workspace="/work" onAgentTypeTab={onAgentTypeTab} />));
  await act(async () => {});
}
function button(label: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(label) || item.getAttribute("aria-label") === label);
}
async function click(label: string) {
  const target = button(label);
  if (!target) throw new Error(`Missing button ${label}; rendered ${host.textContent}`);
  await act(async () => target.click());
}
async function change(label: string, value: string) {
  const input = host.querySelector<HTMLTextAreaElement>(`textarea[aria-label="${label}"]`);
  if (!input) throw new Error(`Missing textarea ${label}`);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")?.set;
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  onAgentTypeTab = vi.fn();
  api = {
    listAgentBundles: vi.fn().mockResolvedValue({ bundles: [] }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition()),
    getAgentType: vi.fn().mockResolvedValue(type),
    updateAgentPrompt: vi.fn().mockResolvedValue({ name: "coder", system_prompt: "Updated role", layer: "project" }),
    updateAgentDefinition: vi.fn().mockImplementation((_name, body) => Promise.resolve(definition(body))),
    updateAgentType: vi.fn().mockImplementation((_slug, body) => Promise.resolve({ ...type, ...body, version: 3 })),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.restoreAllMocks(); });

describe("Agent Settings System Prompt tab (#2139)", () => {
  it("lists the tab between Session and Agent Type", () => {
    expect(AGENT_SETTINGS_TABS.map(({ id }) => id)).toContain("system-prompt");
    const ids = AGENT_SETTINGS_TABS.map(({ id }) => id);
    expect(ids.indexOf("system-prompt")).toBe(ids.indexOf("session") + 1);
    expect(ids.indexOf("agent-type")).toBe(ids.indexOf("system-prompt") + 1);
  });

  it("loads the role prompt and saves it through the prompt route", async () => {
    await render();
    expect(api.getAgentDefinition).toHaveBeenCalledWith("coder", "/work");
    expect(api.getAgentType).toHaveBeenCalledWith("reviewer", "/work");
    expect(host.querySelector<HTMLTextAreaElement>('[aria-label="Role Prompt"]')?.value).toBe("Stored role prompt");
    expect(host.textContent).toContain("Changes apply to this agent.");
    await change("Role Prompt", "Updated role"); await click("Save Changes");
    expect(api.updateAgentPrompt).toHaveBeenCalledWith("coder", { text: "Updated role", scope: "project", workspace: "/work" });
    expect(host.textContent).toContain("System Prompt Saved");
  });

  it("hides its toast after six seconds, as the design does", async () => {
    await render();
    await change("Role Prompt", "Updated role");
    vi.useFakeTimers();
    try {
      await click("Save Changes");
      expect(host.textContent).toContain("System Prompt Saved");
      await act(async () => { vi.advanceTimersByTime(5_900); });
      expect(host.textContent).toContain("System Prompt Saved");
      await act(async () => { vi.advanceTimersByTime(200); });
      expect(host.textContent).not.toContain("System Prompt Saved");
    } finally {
      vi.useRealTimers();
    }
  });

  it("orders sections and uses enabled sections for a null override", async () => {
    await render();
    const rows = [...host.querySelectorAll("h3")].map((item) => item.textContent);
    expect(rows).toEqual(["Role", "Checks"]);
    expect(button("Remove Role")?.getAttribute("aria-pressed")).toBe("true");
    expect(button("Add Checks")?.getAttribute("aria-pressed")).toBe("false");
  });

  it("uses an array override and saves an empty selection when every section is removed", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition({ sections: ["checks"] }));
    await render();
    expect(button("Add Role")?.getAttribute("aria-pressed")).toBe("false");
    expect(button("Remove Checks")?.getAttribute("aria-pressed")).toBe("true");
    await click("Remove Checks"); await click("Save Changes");
    expect(api.updateAgentDefinition).toHaveBeenCalledWith("coder", { type: "reviewer", sections: [], scope: "project", workspace: "/work" });
  });

  it("leaves section selection untouched when no toggles changed", async () => {
    await render(); await change("Role Prompt", "Changed prompt"); await click("Save Changes");
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
  });

  it("switches provider variants in the section list", async () => {
    await render();
    await click("OpenAI");
    expect(host.textContent).toContain("Check with OpenAI");
  });

  it("names provider variants as the design does", async () => {
    await render();
    expect(button("OpenAI")).toBeTruthy();
    expect(button("openai")).toBeFalsy();
  });

  it("saves a full type with base_version and shows the section toast", async () => {
    await render(); await click("Edit Checks"); await change("Edit Checks", "Updated section"); await click("Save Section");
    expect(api.updateAgentType).toHaveBeenCalledWith("reviewer", expect.objectContaining({
      name: "Reviewer", description: "Reviews changes", section_order: ["role", "checks"], base_version: 2,
      sections: expect.arrayContaining([expect.objectContaining({ id: "checks", text: "Updated section" })]),
    }));
    expect(host.textContent).toContain("Checks Saved");
  });

  it("keeps a section edit visible on a stale save", async () => {
    api.updateAgentType.mockRejectedValueOnce(Object.assign(new Error("stale"), { status: 409 }));
    await render(); await click("Edit Checks"); await change("Edit Checks", "Unsaved section"); await click("Save Section");
    expect(host.querySelector<HTMLTextAreaElement>('[aria-label="Edit Checks"]')?.value).toBe("Unsaved section");
    expect(host.textContent).toContain("This type changed elsewhere.");
    expect(button("Reload Type")).toBeTruthy();
  });

  it("shows an untyped agent's role prompt and Agent Type link without sections", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition({ type: null, sections: null }));
    await render();
    expect(host.querySelector('[aria-label="Role Prompt"]')).toBeTruthy();
    expect(host.textContent).toContain("No Agent Type. Choose one in Agent Type.");
    expect(host.querySelectorAll("h3")).toHaveLength(0);
  });

  it("opens the Agent Type tab from Used By", async () => {
    await render(); await click("Reviewer");
    expect(onAgentTypeTab).toHaveBeenCalledWith("agent-type");
  });
});
