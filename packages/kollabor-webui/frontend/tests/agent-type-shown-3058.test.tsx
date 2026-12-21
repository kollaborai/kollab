// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { AgentTypeAssignment } from "@/components/panels/AgentTypeAssignment";
import { NewAgentDialog } from "@/components/agents/NewAgentDialog";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AgentWelcome, WelcomeContext } from "@/components/Thread";
import { AgentTypeNamesContext } from "@/hooks/use-agent-type-names";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { PanelHost } from "@/components/panels/PanelHost";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { SidebarProvider } from "@/components/ui/sidebar";
import { poolSeenBy } from "@/components/shell/live-agent";
import { targetsOn } from "@/components/shell/agent-network";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("@/components/agents/Avatar", async (original) => ({ ...(await original<typeof import("@/components/agents/Avatar")>()), MascotAvatar: () => <span /> }));

vi.mock("@/components/shell/WorkspacePicker", () => ({ WorkspacePicker: () => <span>Folder</span> }));
vi.mock("@/components/shell/ModelPicker", () => ({ ModelPicker: () => <span>Model</span> }));
const role = (slug: string, name: string) => ({ slug, name, description: "", version: 1, updated_at: "2026-01-01", agents: 1, tools: ["*"], skills: [], sections: [], section_order: [], enabled_sections: [] });
const restaurant = role("restaurant-manager", "Restaurant Manager");
const kitchen = role("kitchen-manager", "Kitchen Manager");
let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;
const click = async (text: string) => { const b = [...document.querySelectorAll("button")].find((e) => e.textContent?.trim().includes(text)); expect(b).toBeTruthy(); await act(async () => b!.click()); };
const input = async (value: string) => { const e = document.querySelector('input[placeholder="Next Free Name"]')!; await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(e, value); e.dispatchEvent(new Event("input", { bubbles: true })); }); };
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = { listAgentTypes: vi.fn().mockResolvedValue({ types: [restaurant, kitchen], count: 2 }), getAgentType: vi.fn().mockImplementation(async (slug: string) => slug === kitchen.slug ? kitchen : restaurant), getAgentDefinition: vi.fn().mockResolvedValue({ name: restaurant.slug, type: null, layer: "bundled" }), listTools: vi.fn().mockResolvedValue({ tools: [] }), listSkills: vi.fn().mockResolvedValue({ skills: [] }), listProfiles: vi.fn().mockResolvedValue({ profiles: [] }), updateAgentDefinition: vi.fn().mockResolvedValue({ type: kitchen.slug }), getSessionContext: vi.fn().mockResolvedValue({ used: 0, window: 0, status: "idle" }), getSessionMcp: vi.fn().mockResolvedValue({ servers: {} }), listMcpServers: vi.fn().mockResolvedValue({ servers: {} }), saveMyAgent: vi.fn().mockImplementation(async (name: string, body: object) => ({ name, ...body, ref: `my-agents/${name}` })) };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
const entry = (roster: string) => ({ name: "freeman", display_name: "Freeman", roster, agent: restaurant.slug, active: true });
async function assignment(roster: string) {
  await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent={restaurant.slug} agentName="Freeman" workspace="/work" agentEntry={entry(roster)} />));
}
async function dialog(agents = [{ ...entry("my-agents"), active: false }]) {
  const start = vi.fn().mockResolvedValue(true);
  await act(async () => root.render(<TooltipProvider><NewAgentDialog api={api as unknown as EngineApi} open onOpenChange={vi.fn()} bundles={[{ name: restaurant.slug }, { name: kitchen.slug }]} runningNames={[]} agents={agents} workspacePath="/work" onWorkspaceChange={vi.fn()} profiles={[]} selectedProfile="default" selectedModel="" selectedEffort="" onModelPick={vi.fn()} busy={false} onStart={start} onLaunchTeam={vi.fn()} onManageProfiles={vi.fn()} /></TooltipProvider>));
  return start;
}
describe("saved agents and type assignment #3058", () => {
  it.each(["my-agents", ""])("uses the running type and saves a %s agent on reassignment", async (roster) => {
    await assignment(roster);
    const row = [...host.querySelectorAll('[data-testid="agent-type-choice"]')].find((e) => e.textContent?.includes("Restaurant Manager"));
    expect(row?.textContent).toContain("Current");
    expect(row?.getAttribute("aria-pressed")).toBe("true");
    await click("Kitchen Manager"); await click("Use For Freeman");
    expect(api.saveMyAgent).toHaveBeenCalledWith("freeman", { display_name: "Freeman", agent: "kitchen-manager" }, "/work");
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Freeman runs Restaurant Manager now. Kitchen Manager applies the next time Freeman starts.");
    const after = (name: string) => [...host.querySelectorAll('[data-testid="agent-type-choice"]')].find((e) => e.textContent?.includes(name))?.textContent ?? "";
    expect(after("Kitchen Manager")).toContain("Current");
    expect(after("Restaurant Manager")).not.toContain("Current");
  });
  it("marks the saved type Current and says it waits for a restart", async () => {
    const pending = { ...entry("my-agents"), agent_type: kitchen.slug };
    await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent={restaurant.slug} agentName="Freeman" workspace="/work" agentEntry={pending} />));
    const row = (name: string) => [...host.querySelectorAll('[data-testid="agent-type-choice"]')].find((e) => e.textContent?.includes(name))?.textContent ?? "";
    expect(row("Kitchen Manager")).toContain("Current");
    expect(host.textContent).toContain("Freeman runs Restaurant Manager now. Kitchen Manager applies the next time Freeman starts.");
  });
  it("keeps shared bundle assignment for a persona in another roster", async () => {
    await assignment("marketing-crew"); await click("Kitchen Manager"); await click("Use For Freeman");
    expect(api.updateAgentDefinition).toHaveBeenCalled(); expect(api.saveMyAgent).not.toHaveBeenCalled();
  });
  it("saves the typed name before starting with the returned ref", async () => {
    const start = await dialog([]); await input("  Freeman  "); await click("Restaurant Manager"); await click("Start Agent");
    expect(api.saveMyAgent).toHaveBeenCalledWith("freeman", { display_name: "Freeman", agent: "restaurant-manager" }, "/work");
    expect(start).toHaveBeenCalledWith({ agent: "restaurant-manager", identity: "my-agents/freeman" });
    expect(api.saveMyAgent.mock.invocationCallOrder[0]).toBeLessThan(start.mock.invocationCallOrder[0]);
  });
  it("rejects a name without letters or digits", async () => { await dialog([]); await input("!!!"); expect(document.body.textContent).toContain("Use at least one letter or digit."); });
  it("explains when an existing saved agent changes type", async () => { await dialog(); await input("Freeman"); await click("Kitchen Manager"); expect(document.body.textContent).toContain("Freeman exists; starting it changes its type to Kitchen Manager."); });
});

describe("type labels on agent surfaces #3058", () => {
  it("shows the type below the name in the empty chat and omits unknown types", async () => {
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{ "restaurant-manager": "Restaurant Manager" }}><WelcomeContext.Provider value={{ name: "freeman", pool: entry("my-agents") }}><AgentWelcome /></WelcomeContext.Provider></AgentTypeNamesContext.Provider>));
    expect(host.querySelector("h1")?.nextElementSibling?.textContent).toBe("Restaurant Manager");
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{}}><WelcomeContext.Provider value={{ name: "freeman", pool: entry("my-agents") }}><AgentWelcome /></WelcomeContext.Provider></AgentTypeNamesContext.Provider>));
    expect(host.textContent).not.toContain("Restaurant Manager");
  });
  it("shows the type in the session panel header and falls back when unknown", async () => {
    window.matchMedia = (() => ({ matches: false, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    const session = { session_id: "s1", name: "chat", identity: "freeman", agent: restaurant.slug, workspace: "/work" };
    const props = { api: api as unknown as EngineApi, session: session as never, profiles: [], pool: [entry("my-agents")], onStatus: vi.fn(), onSessionUpdated: vi.fn(), onOpenSettings: vi.fn(), onHistoryCleared: vi.fn(), view: "chat" as const, onViewChange: vi.fn(), sheetOpen: false, onSheetOpenChange: vi.fn() };
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{ "restaurant-manager": "Restaurant Manager" }}><TooltipProvider><SessionPanel {...props} /></TooltipProvider></AgentTypeNamesContext.Provider>));
    expect(host.textContent).toContain("Restaurant Manager · chat");
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{}}><TooltipProvider><SessionPanel {...props} /></TooltipProvider></AgentTypeNamesContext.Provider>));
    expect(host.textContent).not.toContain("Restaurant Manager");
  });
  it("shows the type in Agent Settings and omits an unknown type", async () => {
    const session = { session_id: "s1", identity: "freeman", agent: restaurant.slug, workspace: "/work" };
    const props = { api: api as unknown as EngineApi, session: session as never, agentEntry: entry("my-agents"), displayName: "Freeman", profiles: [], open: true, onOpenChange: vi.fn(), tab: "session" as const, onTabChange: vi.fn(), intent: null, onChanged: vi.fn(), onSessionUpdated: vi.fn(), mode: "agent" as const, agentTab: "agent-type" as const };
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{ "restaurant-manager": "Restaurant Manager" }}><PanelHost {...props} /></AgentTypeNamesContext.Provider>));
    expect(document.body.textContent).toContain("For Freeman · Restaurant Manager");
    await act(async () => root.render(<AgentTypeNamesContext.Provider value={{}}><PanelHost {...props} /></AgentTypeNamesContext.Provider>));
    expect(document.body.textContent).not.toContain("For Freeman · Restaurant Manager");
  });
  it("shows the type before the folder on a sidebar row and falls back when unknown", async () => {
    const props = { sessions: [{ session_id: "s1", identity: "freeman", agent: restaurant.slug, workspace: "/home", active: true }], profiles: [], api, agents: [entry("my-agents")], liveAgents: [], network: { networks: [], device: "Local", remote: [] }, offline: [], hiddenAgents: { hidden: [], error: null, hide: vi.fn(), show: vi.fn(), showAll: vi.fn() }, sidebarOrder: { order: [], save: vi.fn() }, bundles: [], workspacePath: "/home", runningNames: [], builderBundles: [], selectedProfile: "", activeId: null, busy: false, selectedModel: "", selectedEffort: "" } as unknown as Parameters<typeof AppSidebar>[0];
    const render = (names: Record<string, string>) => renderToStaticMarkup(<AgentTypeNamesContext.Provider value={names}><SidebarProvider><AppSidebar {...props} /></SidebarProvider></AgentTypeNamesContext.Provider>);
    expect(render({ "restaurant-manager": "Restaurant Manager" })).toContain("Restaurant Manager · home");
    expect(render({})).not.toContain("Restaurant Manager · home");
  });
});

it("uses the running process type when the same name runs in different folders", () => {
  const pool = [entry("my-agents")];
  const live = [{ name: "freeman", agent_id: "other", agent: "kitchen-manager", agent_type: "kitchen-manager", project: "/other", state: "idle", current_task: "", solo: false }];
  const seen = poolSeenBy(pool, live, { identity: "freeman", instance: "other", workspace: "/other" });
  expect(seen[0].agent).toBe("kitchen-manager");
  expect(seen[0].agent_type).toBe("kitchen-manager");
});

it("carries a remote agent type into its chat", () => {
  const targets = targetsOn("device-2", [{ name: "freeman", device: "device-2", agent_type: "restaurant-manager", display_name: "Freeman" }]);
  expect(targets.agents[0]).toMatchObject({ name: "freeman", agent: "restaurant-manager", agent_type: "restaurant-manager" });
});


it("saves an existing unrostered agent under its normalized name", async () => {
  const running = { ...entry(""), name: "Freeman" };
  await act(async () => root.render(<AgentTypeAssignment api={api as unknown as EngineApi} agent={restaurant.slug} agentName="Freeman" workspace="/work" agentEntry={running} />));
  await click("Kitchen Manager"); await click("Use For Freeman");
  expect(api.saveMyAgent).toHaveBeenCalledWith("freeman", { display_name: "Freeman", agent: "kitchen-manager" }, "/work");
});
