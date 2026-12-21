// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentBundleEntry, AgentType, EngineApi } from "@/api";
import { NewAgentDialog } from "@/components/agents/NewAgentDialog";
import { sessionAgentFields } from "@/components/agents/new-agent-start";
import { TooltipProvider } from "@/components/ui/tooltip";
import { DialogTrigger } from "@/components/ui/dialog";

vi.mock("@/components/shell/WorkspacePicker", () => ({
  WorkspacePicker: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <button type="button" id="new-session-workspace" onClick={() => onChange("/other")}>{value || "Default Folder"}</button>
  ),
}));
vi.mock("@/components/shell/ModelPicker", () => ({
  ModelPicker: () => <button type="button" id="new-session-model">Model and Effort</button>,
}));

const types = [
  { slug: "analyst", name: "Analytics Lead", description: "Reads the numbers", agents: 0, version: 1, updated_at: "now" },
  { slug: "engineer", name: "Engineer", description: "Builds things", agents: 0, version: 1, updated_at: "now" },
  { slug: "helper", name: "Helper", description: "Helps out", agents: 0, version: 1, updated_at: "now" },
  { slug: "custom", name: "Custom Type", description: "No bundle", agents: 0, version: 1, updated_at: "now" },
];
const bundles: AgentBundleEntry[] = [
  { name: "analyst", division: "Business" },
  { name: "engineer", division: "Engineering" },
  { name: "helper" },
];
const fullType = (slug: string): AgentType => ({
  ...types.find((type) => type.slug === slug)!, tools: ["read", "write"], skills: ["research"],
  section_order: [], enabled_sections: [], sections: [],
});

let root: Root;
let host: HTMLDivElement;
let api: { listAgentTypes: ReturnType<typeof vi.fn>; getAgentType: ReturnType<typeof vi.fn>; saveMyAgent: ReturnType<typeof vi.fn> };
const click = async (element: Element | null | undefined) => {
  expect(element).toBeTruthy();
  await act(async () => (element as HTMLElement).click());
};
const button = (text: string) => [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === text);
const typeInto = async (element: HTMLInputElement, value: string) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
};
const nameInput = () => document.querySelector('input[placeholder="Next Free Name"]') as HTMLInputElement;
const searchInput = () => document.querySelector('input[aria-label="Search Agent Types"]') as HTMLInputElement;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types, count: types.length }),
    getAgentType: vi.fn().mockImplementation(async (slug: string) => fullType(slug)),
    saveMyAgent: vi.fn().mockImplementation(async (name: string) => ({ ref: `my-agents/${name}` })),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

async function render(overrides: Record<string, unknown> = {}) {
  const props = {
    api: api as unknown as EngineApi, open: true, onOpenChange: vi.fn(), bundles,
    runningNames: [], workspacePath: "/work", onWorkspaceChange: vi.fn(), profiles: [],
    selectedProfile: "default", selectedModel: "", selectedEffort: "", onModelPick: vi.fn(),
    busy: false, creationError: null, onStart: vi.fn().mockResolvedValue(true),
    onLaunchTeam: vi.fn(), onManageProfiles: vi.fn(), ...overrides,
  };
  await act(async () => root.render(<TooltipProvider><NewAgentDialog {...props} /></TooltipProvider>));
  return props;
}

describe("New Agent builder #3058", () => {
  it("groups startable Agent Types by bundle division and filters them by search", async () => {
    await render();
    expect(document.body.textContent).toContain("Business");
    expect(document.body.textContent).toContain("Engineering");
    expect(document.body.textContent).toContain("Other");
    expect(document.body.textContent).toContain("Reads the numbers");
    expect(document.body.textContent).not.toContain("Custom Type");
    await typeInto(searchInput(), "builds");
    expect(document.body.textContent).toContain("Engineer");
    expect(document.body.textContent).not.toContain("Analytics Lead");
    expect(document.body.textContent).not.toContain("Helper");
  });

  it("shows the selected Agent Type's tool and skill counts", async () => {
    await render();
    await click(button("Analytics LeadReads the numbers"));
    expect(api.getAgentType).toHaveBeenCalledWith("analyst", "/work");
    expect(document.body.textContent).toContain("2 Tools · 1 Skill");
  });

  it("starts with the Agent Type slug and trimmed identity", async () => {
    const props = await render();
    await click(button("EngineerBuilds things"));
    await typeInto(nameInput(), "  Analytics Lead  ");
    await click(button("Start Agent"));
    expect(props.onStart).toHaveBeenCalledWith({ agent: "engineer", identity: "my-agents/analytics-lead" });
  });

  it("omits identity for an empty name", async () => {
    const props = await render();
    await click(button("HelperHelps out"));
    await typeInto(nameInput(), "   ");
    await click(button("Start Agent"));
    expect(props.onStart).toHaveBeenCalledWith({ agent: "helper" });
  });

  it("blocks a running slug and normalizes punctuation", async () => {
    await render({ runningNames: ["analytics-lead"] });
    await click(button("EngineerBuilds things"));
    await typeInto(nameInput(), " Analytics Lead ");
    expect(document.body.textContent).toContain("An agent named Analytics Lead is already running in this folder.");
    expect(button("Start Agent")?.disabled).toBe(true);
    await typeInto(nameInput(), "analytics lead");
    expect(button("Start Agent")?.disabled).toBe(true);
    await typeInto(nameInput(), "one/two");
    expect(button("Start Agent")?.disabled).toBe(false);
  });

  it("checks a typed name against the newly selected folder", async () => {
    function Harness() {
      const [folder, setFolder] = useState("/work");
      return <NewAgentDialog api={api as unknown as EngineApi} open onOpenChange={vi.fn()} bundles={bundles} runningNames={folder === "/work" ? ["taken"] : []} workspacePath={folder} onWorkspaceChange={setFolder} profiles={[]} selectedProfile="default" selectedModel="" selectedEffort="" onModelPick={vi.fn()} busy={false} onStart={vi.fn().mockResolvedValue(true)} onLaunchTeam={vi.fn()} onManageProfiles={vi.fn()} />;
    }
    await act(async () => root.render(<TooltipProvider><Harness /></TooltipProvider>));
    await click(button("EngineerBuilds things"));
    await typeInto(nameInput(), "Taken");
    expect(button("Start Agent")?.disabled).toBe(true);
    await click(document.querySelector("#new-session-workspace"));
    await click(button("EngineerBuilds things"));
    expect(button("Start Agent")?.disabled).toBe(false);
    expect(api.getAgentType).toHaveBeenCalledWith("engineer", "/other");
  });

  it("keeps the dialog open and shows the engine's error after a failed start", async () => {
    const start = vi.fn().mockResolvedValue(false);
    function Harness() {
      const [error, setError] = useState<string | null>(null);
      return <NewAgentDialog api={api as unknown as EngineApi} open onOpenChange={vi.fn()} bundles={bundles} runningNames={[]} workspacePath="/work" onWorkspaceChange={vi.fn()} profiles={[]} selectedProfile="default" selectedModel="" selectedEffort="" onModelPick={vi.fn()} busy={false} creationError={error} onStart={async (pick) => { await start(pick); setError("Engine refused this start."); return false; }} onLaunchTeam={vi.fn()} onManageProfiles={vi.fn()} />;
    }
    await act(async () => root.render(<TooltipProvider><Harness /></TooltipProvider>));
    await click(button("EngineerBuilds things"));
    await click(button("Start Agent"));
    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    expect(document.body.textContent).toContain("Engine refused this start.");
  });

  it("shows the empty state and the load-error retry", async () => {
    api.listAgentTypes.mockResolvedValueOnce({ types: [], count: 0 });
    await render();
    expect(document.body.textContent).toContain("No Agent Types yet.");
    await act(async () => root.unmount());
    root = createRoot(host);
    api.listAgentTypes.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ types, count: types.length });
    await render();
    expect(document.body.textContent).toContain("Could not load Agent Types.");
    await click(button("Try Again"));
    expect(document.body.textContent).toContain("Engineer");
  });

  it("keeps the list usable when the selected Agent Type details fail", async () => {
    api.getAgentType.mockRejectedValueOnce(new Error("offline"));
    await render();
    await click(button("HelperHelps out"));
    expect(button("Start Agent")?.disabled).toBe(false);
    expect(document.body.textContent).not.toContain("2 Tools · 1 Skill");
    expect(document.body.textContent).toContain("Engineer");
  });

  it("returns focus to the builder trigger on Cancel", async () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return <NewAgentDialog api={api as unknown as EngineApi} open={open} onOpenChange={setOpen} trigger={<DialogTrigger asChild><button type="button">Open Builder</button></DialogTrigger>} bundles={bundles} runningNames={[]} workspacePath="/work" onWorkspaceChange={vi.fn()} profiles={[]} selectedProfile="default" selectedModel="" selectedEffort="" onModelPick={vi.fn()} busy={false} onStart={vi.fn().mockResolvedValue(true)} onLaunchTeam={vi.fn()} onManageProfiles={vi.fn()} />;
    }
    await act(async () => root.render(<TooltipProvider><Harness /></TooltipProvider>));
    const trigger = button("Open Builder")!;
    trigger.focus();
    await click(trigger);
    await click(button("Cancel"));
    // Radix returns focus after the close settles: wait for it.
    await vi.waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("keeps the explicit Agent Type and omits an empty identity in the session request", () => {
    const fallback = { agent: "default", identity: "existing-roster-name" };
    expect(JSON.parse(JSON.stringify(sessionAgentFields({ agent: "engineer" }, fallback)))).toEqual({ agent: "engineer" });
    expect(sessionAgentFields({ agent: "engineer", identity: "Analytics Lead" }, fallback)).toEqual({ agent: "engineer", identity: "Analytics Lead" });
    expect(sessionAgentFields({ identity: "offline-agent" }, fallback)).toEqual({ agent: undefined, identity: "offline-agent" });
  });

  it("offers retry when the bundle list fails", async () => {
    const retryBundles = vi.fn();
    await render({ bundlesError: true, onRetryBundles: retryBundles });
    expect(document.body.textContent).toContain("Could not load Agent Types.");
    await click(button("Try Again"));
    expect(retryBundles).toHaveBeenCalledOnce();
  });

  it("locks fields and shows progress while starting", async () => {
    await render({ busy: true });
    expect(nameInput().disabled).toBe(true);
    expect(searchInput().disabled).toBe(true);
    expect(document.body.textContent).toContain("Starting Agent");
  });
});
