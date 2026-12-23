// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";

const oldType = {
  slug: "reviewer", name: "Reviewer", description: "Reviews changes", version: 2,
  updated_at: "2026-01-01T00:00:00Z", section_order: ["role"], enabled_sections: ["role"],
  tools: ["*"], skills: [], sections: [{ id: "role", title: "Role", text: "Review carefully", provider_variants: [] }],
};
const otherType = { ...oldType, slug: "researcher", name: "Researcher", description: "Finds evidence", version: 1 };
const definition = (type: string | null = oldType.slug, extra: Record<string, unknown> = {}) => ({
  name: "coder", system_prompt: "", description: null, tools: null, skills: [], layer: "project" as const,
  type, sections: null, effective_sections: ["role"], type_missing: false, ...extra,
});

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function render(propsApi = api) {
  await act(async () => root.render(<AgentTypeAssignment api={propsApi as unknown as EngineApi} agent="coder" workspace="/work" />));
  await act(async () => {});
}

function button(label: string) {
  return [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(label) || item.getAttribute("aria-label") === label);
}

function choice(name: string) {
  return [...host.querySelectorAll<HTMLElement>('[data-testid="agent-type-choice"]')]
    .find((item) => item.querySelector("span")?.textContent === name);
}

async function click(label: string) {
  const target = button(label);
  if (!target) throw new Error(`Missing button ${label}; rendered ${host.textContent}`);
  await act(async () => target.click());
}

async function change(label: string, value: string) {
  const input = [...host.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input,textarea")]
    .find((item) => item.getAttribute("aria-label") === label || item.getAttribute("placeholder") === label);
  if (!input) throw new Error(`Missing input ${label}`);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")?.set;
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...oldType, agents: 2 }, { ...otherType, agents: 4 }], count: 2 }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition()),
    getAgentType: vi.fn().mockResolvedValue(oldType),
    listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
    updateAgentDefinition: vi.fn().mockImplementation((_name, body) => Promise.resolve(definition(body.type ?? null))),
    createAgentType: vi.fn().mockResolvedValue({ ...oldType, slug: "reviewer-copy", name: "Reviewer Copy", version: 1 }),
    updateAgentType: vi.fn().mockResolvedValue({ ...oldType, version: 3, name: "Reviewer Updated" }),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [{ version: 2, updated_at: oldType.updated_at }, { version: 1, updated_at: oldType.updated_at }], count: 2 }),
    restoreAgentTypeVersion: vi.fn().mockResolvedValue({ ...oldType, version: 3 }),
  };
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Agent Settings Agent Type tab (#2050)", () => {
  it("adds the Agent Type tab with the approved label", () => {
    expect(AGENT_SETTINGS_TABS.find(({ id }) => id === "agent-type")).toMatchObject({ id: "agent-type", label: "Agent Type" });
  });

  it("shows the shared types list and opens the assigned type in the editor", async () => {
    await render();
    expect(api.getAgentDefinition).toHaveBeenCalledWith("coder", "/work");
    expect(host.textContent).toContain("Reviewer");
    expect(host.textContent).toContain("2 Shared Types");
    expect(host.textContent).toContain("Assigned To coder");
    expect(host.querySelectorAll('[data-testid="agent-type-choice"]')).toHaveLength(2);
    expect([...host.querySelectorAll('[data-testid="agent-type-choice"]')].map((row) => row.textContent)).not.toContain("Reviews changes");
    expect(host.textContent).toContain("Edit Agent Type");
    expect(button("Edit Role")).toBeTruthy();
    expect(host.textContent).toContain("Used By 2 Agents");
  });

  it("shows when the viewed type was really last updated", async () => {
    api.getAgentType.mockResolvedValue({ ...oldType, updated_at: "2026-03-15T12:00:00Z" });
    await render();
    expect(host.textContent).toContain("Version 2 · Last Updated");
    expect(host.textContent).not.toContain("Last Updated Today");
    expect(host.textContent).toContain("2026");
  });

  it("draws the provider switch as the design's segmented control", async () => {
    await render();
    const group = host.querySelector<HTMLElement>('[role="group"][aria-label="Prompt provider variant"]');
    expect(group).toBeTruthy();
    for (const name of segmentedTrack.split(/\s+/).filter(Boolean)) expect(group!.classList).toContain(name);
    const selected = [...group!.querySelectorAll("button")].find((item) => item.getAttribute("aria-pressed") === "true");
    expect(selected?.textContent).toBe("All Providers");
    for (const name of segmentedItem(true).split(/\s+/).filter(Boolean)) expect(selected!.classList).toContain(name);
  });

  it("says Today only for a type updated today", async () => {
    api.getAgentType.mockResolvedValue({ ...oldType, updated_at: new Date().toISOString() });
    await render();
    expect(host.textContent).toContain("Last Updated Today");
  });

  it("opens a different type without assigning it, then assigns with Use For", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await render();
    await click("Researcher");
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
    expect(button("Use For coder")).toBeTruthy();
    await click("Use For coder");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { type: "researcher", scope: "project", workspace: "/work" });
    expect(host.textContent).toContain("Using Researcher For coder");
  });

  it("puts Use For and Save Agent Type right after Description, as the design does", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await render();
    await click("Researcher");
    const description = host.querySelector('textarea[aria-label="Description"]');
    const sections = [...host.querySelectorAll("h2")].find((item) => item.textContent === "System Prompt Sections");
    const order = [description, button("Use For coder"), button("Save Agent Type"), sections];
    for (const node of order) expect(node).toBeTruthy();
    for (let i = 1; i < order.length; i += 1) {
      expect(order[i - 1]!.compareDocumentPosition(order[i]!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  });

  it("uses the designed shared editor and the create toast copy", async () => {
    await render();
    expect(host.textContent).toContain("Edit Agent Type");
    expect(button("Edit Role")).toBeTruthy();
    expect(button("Move Role up")).toBeTruthy();
    expect(button("Move Role down")).toBeTruthy();
    expect([...host.querySelectorAll("button")].some((item) => ["Move Up", "Move Down", "Add Role", "Remove Role"].includes(item.textContent?.trim() ?? ""))).toBe(false);
    expect(host.querySelector('[role="group"][aria-label="Prompt provider variant"]')).toBeTruthy();
    expect(host.querySelector('[role="group"][aria-label="Tool Access"]')).toBeTruthy();

    await click("New Agent Type");
    expect(api.createAgentType).not.toHaveBeenCalled();
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
    await click("Save Agent Type");
    expect(host.textContent).toContain("New Agent Type Created");
  });

  it("creates a copy from the assigned type with edits, then assigns the new slug", async () => {
    await render();
    await change("Type Name", "Reviewer Copy");
    await click("Save Agent Type");
    await click("Create a New Agent Type");
    expect(api.createAgentType).toHaveBeenCalledWith(expect.objectContaining({ copy_from: "reviewer", name: "Reviewer Copy", sections: oldType.sections }));
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { type: "reviewer-copy", scope: "project", workspace: "/work" });
  });

  it("hides its toast after six seconds, as the design does", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await render();
    await click("Researcher");
    vi.useFakeTimers();
    try {
      await click("Use For coder");
      expect(host.textContent).toContain("Using Researcher For coder");
      await act(async () => { vi.advanceTimersByTime(5_900); });
      expect(host.textContent).toContain("Using Researcher For coder");
      await act(async () => { vi.advanceTimersByTime(200); });
      expect(host.textContent).not.toContain("Using Researcher For coder");
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the type counts true after Use For", async () => {
    api.listAgentTypes
      .mockResolvedValueOnce({ types: [{ ...oldType, agents: 2 }, { ...otherType, agents: 4 }], count: 2 })
      .mockResolvedValue({ types: [{ ...oldType, agents: 1 }, { ...otherType, agents: 5 }], count: 2 });
    api.getAgentType.mockImplementation((slug: string) => Promise.resolve(slug === otherType.slug ? otherType : oldType));
    await render();
    await click("Researcher");
    await click("Use For coder");
    expect(host.textContent).toContain("Used By 5 Agents");
    expect(choice("Reviewer")?.textContent).toContain("1 Agent");
    expect(choice("Reviewer")?.textContent).not.toContain("2 Agents");
  });

  it("keeps the type counts true after Create Agent Type", async () => {
    api.listAgentTypes
      .mockResolvedValueOnce({ types: [{ ...oldType, agents: 2 }, { ...otherType, agents: 4 }], count: 2 })
      .mockResolvedValue({ types: [{ ...oldType, agents: 1 }, { ...otherType, agents: 4 }, { ...oldType, slug: "reviewer-copy", name: "Reviewer Copy", version: 1, agents: 1 }], count: 3 });
    await render();
    await click("New Agent Type");
    await click("Save Agent Type");
    expect(choice("Reviewer")?.textContent).toContain("1 Agent");
    expect(choice("Reviewer Copy")?.textContent).toContain("Assigned To coder");
  });

  it("lists a copy saved with Create A New Agent Type", async () => {
    api.listAgentTypes
      .mockResolvedValueOnce({ types: [{ ...oldType, agents: 2 }, { ...otherType, agents: 4 }], count: 2 })
      .mockResolvedValue({ types: [{ ...oldType, agents: 1 }, { ...otherType, agents: 4 }, { ...oldType, slug: "reviewer-copy", name: "Reviewer Copy", version: 1, agents: 1 }], count: 3 });
    await render();
    await change("Type Name", "Reviewer Copy");
    await click("Save Agent Type");
    await click("Create a New Agent Type");
    expect(choice("Reviewer Copy")?.textContent).toContain("Assigned To coder");
    expect(choice("Reviewer")?.textContent).toContain("1 Agent");
  });

  it("names a created but unassigned type when assignment fails", async () => {
    api.updateAgentDefinition.mockRejectedValueOnce(new Error("assignment rejected"));
    await render();
    await click("New Agent Type");
    await click("Save Agent Type");
    expect(host.textContent).toContain("Reviewer Copy");
    expect(host.textContent).toContain("assignment rejected");
  });

  it("applies edits to all assigned agents with the current base version", async () => {
    await render();
    await change("Type Name", "Reviewer Updated");
    await click("Save Agent Type");
    await click("Apply To All 2 Agents");
    expect(api.updateAgentType).toHaveBeenCalledWith("reviewer", expect.objectContaining({ base_version: 2, name: "Reviewer Updated" }));
  });

  it("undoes an apply-all save by restoring the previous version", async () => {
    await render();
    await click("Save Agent Type");
    await click("Apply To All 2 Agents");
    await click("Undo");
    expect(api.restoreAgentTypeVersion).toHaveBeenCalledWith("reviewer", 2, { base_version: 3 });
  });

  it("undoes a copy by assigning the previous type back", async () => {
    await render();
    await click("Save Agent Type");
    await click("Create a New Agent Type");
    await click("Undo");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { type: "reviewer", scope: "project", workspace: "/work" });
  });

  it("offers the available types when the stored type is missing", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition("gone", { type_missing: true }));
    await render();
    expect(host.textContent).toContain("gone");
    expect(button("None")).toBeFalsy();
    expect(host.textContent).toContain("2 Shared Types");
  });

  it("keeps edits and offers reload after a stale type save", async () => {
    api.updateAgentType.mockRejectedValueOnce(Object.assign(new Error("stale"), { status: 409 }));
    await render();
    await change("Type Name", "Local Draft");
    await click("Save Agent Type");
    await click("Apply To All 2 Agents");
    expect(host.querySelector<HTMLInputElement>('input[aria-label="Type Name"]')?.value).toBe("Local Draft");
    expect(button("Reload Type")).toBeTruthy();
  });

  it("shows a plain load error with retry when the agent definition cannot be read", async () => {
    api.getAgentDefinition.mockRejectedValueOnce(new Error("definition unavailable"));
    await render();
    expect(host.textContent).toContain("Couldn't load Agent Types.");
    expect(host.textContent).not.toContain("definition unavailable");
    expect(button("Try Again")).toBeTruthy();
    expect(host.textContent).not.toContain("1 Shared Type");
  });
});
