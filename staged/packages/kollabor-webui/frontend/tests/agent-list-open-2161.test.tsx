// @vitest-environment jsdom
// #2161: the background poll takes the list that the engine has, so opening a list of agents asks for a new one.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { SidebarProvider, useSidebar } from "@/components/ui/sidebar";

vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

const onAgentListOpen = vi.fn();
let element: HTMLElement;
let root: ReturnType<typeof createRoot>;
let width: number;

/** What a phone's menu button does. */
function OpenSidebar() {
  const { toggleSidebar } = useSidebar();
  return <button data-testid="menu" onClick={toggleSidebar} />;
}

async function show(windowWidth: number) {
  width = windowWidth;
  const props = {
    sessions: [], profiles: [], agents: [], liveAgents: [], offline: [], bundles: [],
    launchChoices: [{ ref: "lapis", name: "lapis", rosterLabel: "" }],
    api: { listProfiles: async () => ({ profiles: [] }) },
    network: { networks: [], device: "Local", remote: [] },
    hiddenAgents: { hidden: [], error: null, hide() {}, show() {}, showAll() {} },
    sidebarOrder: { order: [], warning: null, error: null, save() {} },
    selectedProfile: "", selectedIdentity: "", selectedBundle: "", workspacePath: "", selectedModel: "", selectedEffort: "",
    activeId: null, busy: false, onAgentListOpen,
  } as unknown as Parameters<typeof AppSidebar>[0];
  await act(async () => root.render(<SidebarProvider><OpenSidebar /><AppSidebar {...props} /></SidebarProvider>));
}
const press = (name: string) => act(async () => document.querySelector<HTMLElement>(`[data-testid="${name}"]`)!.click());

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  onAgentListOpen.mockClear();
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: width < Number(/max-width: (\d+)/.exec(query)?.[1] ?? 0), media: query, addEventListener() {}, removeEventListener() {},
  }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Element.prototype.scrollIntoView = () => {};
  element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
});
afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
  vi.unstubAllGlobals();
});

it("New Session asks for the newest agents each time it opens", async () => {
  await show(1440);
  expect(onAgentListOpen).not.toHaveBeenCalled();

  await press("new-session-options");
  expect(onAgentListOpen).toHaveBeenCalledTimes(1);
  await press("new-session-options"); // closed again
  expect(onAgentListOpen).toHaveBeenCalledTimes(1);
  await press("new-session-options");
  expect(onAgentListOpen).toHaveBeenCalledTimes(2);
});

it("the list of agents in New Session asks for the newest ones each time it opens", async () => {
  await show(1440);
  await press("new-session-options");
  onAgentListOpen.mockClear();
  const key = (target: Element, name: string) =>
    act(async () => void target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })));

  await key(document.querySelector("#new-session-gem")!, "Enter");
  expect(document.querySelectorAll('[role="option"]')).toHaveLength(1);
  expect(onAgentListOpen).toHaveBeenCalledTimes(1);

  await key(document.querySelector('[role="option"]')!, "Escape");
  expect(document.querySelectorAll('[role="option"]')).toHaveLength(0);
  expect(onAgentListOpen).toHaveBeenCalledTimes(1);
});

it("a phone's list of agents asks for the newest ones when it slides in", async () => {
  await show(390);
  expect(onAgentListOpen).not.toHaveBeenCalled();

  await press("menu");
  expect(onAgentListOpen).toHaveBeenCalledTimes(1);
});
