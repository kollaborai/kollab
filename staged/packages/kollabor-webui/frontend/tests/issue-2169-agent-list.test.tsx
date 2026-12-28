// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Session } from "@/api";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { orderKey } from "@/components/shell/sidebar-order";
import { SidebarProvider, useSidebar } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";

const PHONE = "/relay/v1/phone/";
const COMPUTER = "/";
const NOW = Math.floor(Date.now() / 1000);
const ago = (minutes: number) => NOW - minutes * 60 - 5;

type Times = { Older: number | null; Newer: number | null };
const agents = (times: Times): Session[] => Object.entries(times).map(([name, last_activity]) => (
  { session_id: name.toLowerCase(), identity: name, workspace: "/one", active: true, last_activity }));

describe("the agent list of the phone app (#2169)", () => {
  let host: HTMLDivElement;
  let root: Root;

  /** `drawer`: a phone, whose list opens over the chat. Without it the list is always there, as on a wide tablet. */
  function start(path: string, drawer: boolean) {
    window.history.pushState({}, "", path);
    vi.stubGlobal("matchMedia", () => ({ matches: drawer, addEventListener() {}, removeEventListener() {} }));
  }
  const OTHER = ["First", "Second"].map((name) => (
    { name, device: "Laptop", workspace: "/two", network: "home", handle: `${name.toLowerCase()}@laptop`, state: "idle", online: true }));
  const show = (times: Times, remote: typeof OTHER = []) => act(async () => {
    const props = {
      sessions: agents(times), offline: [], agents: [], liveAgents: [], launchChoices: [], profiles: [], bundles: [],
      api: { listProfiles: async () => ({ profiles: [] }), listAgentBundles: async () => ({ bundles: [] }) }, network: { networks: [], device: "Local", remote },
      hiddenAgents: { hidden: [], error: null, hide() {}, show() {}, showAll() {} },
      sidebarOrder: { order: [], warning: null, error: null, save() {}, beginDrag() {} },
      selectedProfile: "", selectedIdentity: "", selectedBundle: "", workspacePath: "", selectedModel: "", selectedEffort: "",
      activeId: null, busy: false, learnActive: false, whatsNewActive: false,
    } as unknown as Parameters<typeof AppSidebar>[0];
    root.render(<TooltipProvider><SidebarProvider><Menu /><AppSidebar {...props} /></SidebarProvider></TooltipProvider>);
  });
  const Menu = () => {
    const { toggleSidebar } = useSidebar();
    return <button id="menu" onClick={toggleSidebar} />;
  };
  const tapMenu = () => act(async () => { host.querySelector<HTMLButtonElement>("#menu")!.click(); });
  const texts = (selector: string) => [...document.querySelectorAll(selector)].map((node) => node.textContent);
  const names = () => texts(".dock-folder .dock-button:not(.dock-pin) .dock-name");
  const lines = () => texts(".dock-folder .dock-summary");

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    localStorage.clear();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("starts with the agent who did something last", async () => {
    start(PHONE, true);
    await show({ Older: ago(9), Newer: ago(5) });
    await tapMenu();
    expect(names()).toEqual(["Newer", "Older"]);
    expect(lines()).toEqual(["Idle · 5m Ago", "Idle · 9m Ago"]);
  });

  it("moves no row while it is open, and has the new order when it opens again", async () => {
    start(PHONE, true);
    await show({ Older: ago(9), Newer: ago(5) });
    await tapMenu();
    await show({ Older: ago(1), Newer: ago(5) });
    expect(names()).toEqual(["Newer", "Older"]);
    expect(lines()).toEqual(["Idle · 5m Ago", "Idle · 1m Ago"]);
    await tapMenu();
    await tapMenu();
    expect(names()).toEqual(["Older", "Newer"]);
  });

  it("takes the order again after the app came back when the list is always open", async () => {
    start(PHONE, false);
    await show({ Older: ago(9), Newer: ago(5) });
    await show({ Older: ago(1), Newer: ago(5) });
    expect(names()).toEqual(["Newer", "Older"]);
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(names()).toEqual(["Newer", "Older"]); // what it knows is from before
    await show({ Older: ago(1), Newer: ago(4) });
    expect(names()).toEqual(["Older", "Newer"]);
  });

  it("keeps a pinned agent on top", async () => {
    localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ pins: [orderKey("/one", "Older")] }));
    start(PHONE, true);
    await show({ Older: ago(9), Newer: ago(5) });
    await tapMenu();
    expect(texts(".dock-pin .dock-name")).toEqual(["Older"]);
    expect(names()).toEqual(["Newer"]);
  });

  it("has no second line for a person who switched it off", async () => {
    localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ options: { activity: false } }));
    start(PHONE, true);
    await show({ Older: ago(9), Newer: ago(5) });
    await tapMenu();
    expect(names()).toEqual(["Newer", "Older"]);
    expect(lines()).toEqual([]);
  });

  /** A row that can be moved has a drag handle. */
  const movable = () => [...document.querySelectorAll("[data-rfd-drag-handle-draggable-id] .dock-name")].map((node) => node.textContent);

  it("lets no finger move a row, also not one of another computer", async () => {
    start(PHONE, true);
    await show({ Older: ago(9), Newer: ago(5) }, OTHER);
    await tapMenu();
    expect(names()).toEqual(["Newer", "Older", "First", "Second"]);
    expect(movable()).toEqual([]);
  });

  it("lets a person on the computer move all of them", async () => {
    start(COMPUTER, false);
    await show({ Older: ago(9), Newer: ago(5) }, OTHER);
    expect(movable()).toEqual(["Older", "Newer", "First", "Second"]);
  });

  it("leaves the computer's list as it was", async () => {
    start(COMPUTER, false);
    await show({ Older: ago(9), Newer: ago(5) });
    expect(names()).toEqual(["Older", "Newer"]);
    expect(lines()).toEqual(["Idle", "Idle"]);
  });
});
