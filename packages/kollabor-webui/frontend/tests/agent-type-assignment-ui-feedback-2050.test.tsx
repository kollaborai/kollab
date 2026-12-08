// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}

const section = {
  id: "review-style",
  title: "Review Style",
  text: "Report concrete findings.",
  provider_variants: [{ provider: "ollama", text: "Keep reviews concise." }],
};
const type = {
  slug: "reviewer",
  name: "Reviewer",
  description: "Reviews changes",
  version: 2,
  updated_at: "2026-01-01T00:00:00Z",
  section_order: [section.id],
  enabled_sections: [section.id],
  tools: ["*"],
  skills: [],
  sections: [section],
};
const newType = { ...type, slug: "new-type", name: "New Agent Type", version: 1 };
const definition = (agentType: string | null) => ({
  name: "coder",
  system_prompt: "",
  description: null,
  tools: null,
  skills: [],
  layer: "project" as const,
  type: agentType,
  sections: null,
  effective_sections: [section.id],
  type_missing: false,
});

let host: HTMLDivElement;
let root: Root;

function makeAssignmentApi() {
  return {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 2 }], count: 1 }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition(type.slug)),
    getAgentType: vi.fn().mockResolvedValue(type),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    updateAgentDefinition: vi.fn().mockImplementation((_name, body) => Promise.resolve(definition(body.type ?? null))),
    createAgentType: vi.fn().mockResolvedValue(newType),
    updateAgentType: vi.fn().mockResolvedValue({ ...type, version: 3 }),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [], count: 0 }),
    restoreAgentTypeVersion: vi.fn().mockResolvedValue(type),
  };
}

function makeTypesApi() {
  return {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [{ ...type, agents: 2 }], count: 1 }),
    createAgentType: vi.fn().mockResolvedValue(newType),
    getAgentType: vi.fn().mockResolvedValue(type),
    updateAgentType: vi.fn().mockResolvedValue({ ...type, version: 3 }),
    listAgentTypeVersions: vi.fn().mockResolvedValue({ versions: [], count: 0 }),
    restoreAgentTypeVersion: vi.fn().mockResolvedValue(type),
    listTools: vi.fn().mockResolvedValue({ tools: [] }),
    listSkills: vi.fn().mockResolvedValue({ skills: [] }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
  };
}

async function renderAssignment(api = makeAssignmentApi(), agentName = "Coordinator") {
  await act(async () => root.render(
    <AgentTypeAssignment api={api as unknown as EngineApi} agent="coder" agentName={agentName} workspace="/work" />,
  ));
  await act(async () => {});
  return api;
}

async function renderTypes(api = makeTypesApi()) {
  await act(async () => root.render(<AgentTypes api={api as unknown as EngineApi} />));
  await act(async () => {});
  return api;
}

function button(label: string, within: ParentNode = document) {
  return [...within.querySelectorAll<HTMLButtonElement>("button")]
    .find((item) => item.textContent?.includes(label) || item.getAttribute("aria-label") === label);
}

async function click(label: string, within: ParentNode = document) {
  const target = button(label, within);
  if (!target) throw new Error(`Missing button ${label}; rendered ${host.textContent}`);
  await act(async () => target.click());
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

describe("Agent Type feedback fixes (#2050)", () => {
  it("uses the agent display name in assignment copy and toast", async () => {
    const api = makeAssignmentApi();
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await renderAssignment(api, "Coordinator");

    expect(button("Use For Coordinator")).toBeTruthy();
    expect(button("Use For coder")).toBeFalsy();
    await click("Use For Coordinator");
    expect(host.textContent).toContain("Assigned To Coordinator");
    expect(host.textContent).toContain("Using Reviewer For Coordinator");
    expect(host.textContent).not.toContain("For coder");
  });

  it("retries a failed load with plain copy and hides counts until success", async () => {
    const api = makeAssignmentApi();
    api.listAgentTypes
      .mockRejectedValueOnce(new Error("Internal Server Error"))
      .mockResolvedValue({ types: [{ ...type, agents: 2 }], count: 1 });
    await renderAssignment(api);

    expect(host.querySelector('[role="alert"]')?.textContent).toBe("Couldn't load Agent Types.");
    expect(host.textContent).not.toContain("Internal Server Error");
    expect(host.textContent).not.toContain("Shared Types");
    expect(button("Try Again")).toBeTruthy();

    await click("Try Again");
    expect(api.listAgentTypes).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain("1 Shared Type");
    expect(host.querySelector('[role="alert"]')).toBeNull();
  });

  it("opens a local draft and creates or assigns nothing before Save", async () => {
    const api = makeAssignmentApi();
    await renderAssignment(api);

    const createButton = button("Create Agent Type") ?? button("New Agent Type");
    expect(createButton).toBeTruthy();
    await act(async () => createButton!.click());
    await act(async () => {});
    expect(api.createAgentType).not.toHaveBeenCalled();
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
    expect(host.textContent).toContain("New Agent Type");
    expect(createButton?.getAttribute("data-variant")).toBe("secondary");

    await click("Save Agent Type");
    expect(api.createAgentType).toHaveBeenCalledWith({
      name: "New Agent Type",
      description: "",
      section_order: [],
      enabled_sections: [],
      tools: ["*"],
      skills: [],
      sections: [],
    });
    expect(api.updateAgentDefinition).toHaveBeenCalledWith("coder", {
      type: newType.slug,
      scope: "project",
      workspace: "/work",
    });
  });

  it("uses consistent type labels in the assignment tab", async () => {
    const api = makeAssignmentApi();
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await renderAssignment(api);

    expect(host.textContent).toContain("1 Shared Type");
    expect(button("New Agent Type")).toBeTruthy();
    expect(host.textContent).not.toContain("2 shared types");
  });

  it("uses the approved save dialog radius", async () => {
    await renderAssignment();
    await click("Save Agent Type");
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]');
    expect(dialog?.className).toContain("rounded-xl");
    expect(dialog?.className).not.toContain("rounded-3xl");
  });

  it("gives both save choices a visible focus ring", async () => {
    await renderAssignment();
    await click("Save Agent Type");
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]');
    const copy = button("Create A New Agent Type", dialog ?? document) ?? button("Create a New Agent Type", dialog ?? document);
    const applyAll = button("Apply To All 2 Agents", dialog ?? document);
    expect(copy?.className).toContain("focus-visible:ring-2");
    expect(copy?.className).toContain("focus-visible:ring-ring");
    expect(applyAll?.className).toContain("focus-visible:ring-2");
    expect(applyAll?.className).toContain("focus-visible:ring-ring");
  });

  it("places a visible provider label before its segmented group", async () => {
    await renderTypes();
    await click("Reviewer");

    const provider = host.querySelector<HTMLElement>('[role="group"][aria-label="Prompt provider variant"]');
    const visibleProviderLabel = [...host.querySelectorAll("span")].find((item) => item.textContent?.trim() === "Provider");
    expect(visibleProviderLabel).toBeTruthy();
    expect(visibleProviderLabel!.compareDocumentPosition(provider!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("explains what the section star toggle changes", async () => {
    await renderTypes();
    await click("Reviewer");
    expect(button("Remove Review Style")).toBeTruthy();
    expect(button("What is this?")).toBeTruthy();
    await click("What is this?");
    expect(document.body.textContent).toContain("Remove this section from the agent type.");
  });

  it("gives listed editor controls 44px coarse-pointer targets without resizing icons", async () => {
    await renderTypes();
    await click("Reviewer");
    const star = button("Remove Review Style");
    expect(button("Move Review Style up")?.className).toContain("pointer-coarse:size-11");
    expect(button("Move Review Style down")?.className).toContain("pointer-coarse:size-11");
    expect(button("Edit Review Style")?.className).toContain("pointer-coarse:size-11");
    expect(button("Move Review Style up")?.querySelector("svg")?.className.baseVal).toContain("size-4");
    expect(star?.querySelector("svg")?.className.baseVal).toContain("size-9");
    expect(button("All Providers")?.className).toContain("pointer-coarse:min-h-11");
    expect(button("All Providers")?.className).toContain("pointer-coarse:min-w-11");
    expect(button("All Tools")?.className).toContain("pointer-coarse:min-h-11");
    expect(button("Selected Tools")?.className).toContain("pointer-coarse:min-w-11");
    expect(button("Add Section")?.className).toContain("pointer-coarse:min-h-11");

    const api = makeAssignmentApi();
    api.getAgentDefinition.mockResolvedValueOnce(definition(null));
    await renderAssignment(api);
    const create = button("Create Agent Type") ?? button("New Agent Type");
    const useFor = button("Use For coder") ?? button("Use For Coordinator");
    for (const target of [create, useFor, button("Save Agent Type")]) {
      expect(target?.className).toContain("pointer-coarse:min-h-11");
      expect(target?.className).toContain("pointer-coarse:min-w-11");
    }
  });
});
