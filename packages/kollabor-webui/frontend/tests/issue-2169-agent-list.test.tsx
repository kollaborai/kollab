import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { orderKey } from "@/components/shell/sidebar-order";
import { SidebarProvider } from "@/components/ui/sidebar";

function sidebarMarkup(hiddenCount = 0, busy = false) {
  const hiddenAgents = Array.from({ length: hiddenCount }, (_, index) => ({
    key: `hidden-${index}`,
    label: `Agent ${index}`,
    detail: "Hidden for testing",
  }));
  const props = {
    sessions: [
      { session_id: "older", identity: "Older", workspace: "/one", active: true, last_activity: 100 },
      { session_id: "newer", identity: "Newer", workspace: "/one", active: true, last_activity: 200 },
    ],
    profiles: [],
    api: { listProfiles: vi.fn(async () => ({ profiles: [] })) },
    agents: [],
    liveAgents: [],
    launchChoices: [],
    network: { networks: [], device: "Local", remote: [] },
    offline: [],
    hiddenAgents: {
      hidden: hiddenAgents,
      error: null,
      hide: vi.fn(),
      show: vi.fn(),
      showAll: vi.fn(),
    },
    sidebarOrder: { order: [], warning: null, error: null, save: vi.fn() },
    bundles: [],
    selectedProfile: "",
    selectedIdentity: "",
    selectedBundle: "",
    workspacePath: "",
    activeId: null,
    busy,
    selectedModel: "",
    selectedEffort: "",
    onModelPick: vi.fn(),
    onIdentityChange: vi.fn(),
    onBundleChange: vi.fn(),
    onWorkspaceChange: vi.fn(),
    onApps: vi.fn(),
    onAgents: vi.fn(),
    onLaunchTeam: vi.fn(),
    onSettings: vi.fn(),
    onHalt: vi.fn(),
    onLearn: vi.fn(),
    learnActive: false,
    onWhatsNew: vi.fn(),
    whatsNewActive: false,
    onStudio: vi.fn(),
    onManageProfiles: vi.fn(),
    onSelectSession: vi.fn(async () => true),
    onSelectRemote: vi.fn(async () => true),
    onStartOffline: vi.fn(async () => true),
    onCreate: vi.fn(async () => true),
    onDelete: vi.fn(),
    onProperties: vi.fn(),
  } as unknown as Parameters<typeof AppSidebar>[0];

  return renderToStaticMarkup(
    <SidebarProvider>
      <AppSidebar {...props} />
    </SidebarProvider>,
  );
}


describe("phone agent list", () => {
  it("sorts the phone list but keeps the saved desktop order", () => {
    for (const [url, expected] of [["http://localhost/relay/v1/phone/", ["Newer", "Older"]], ["http://localhost/", ["Older", "Newer"]]] as const) {
      const dom = new JSDOM("", { url });
      vi.stubGlobal("window", dom.window);
      vi.stubGlobal("document", dom.window.document);
      vi.stubGlobal("localStorage", dom.window.localStorage);
      const document = new JSDOM(sidebarMarkup()).window.document;
      expect([...document.querySelectorAll(".dock-folder .dock-name")].map((node) => node.textContent)).toEqual(expected);
      vi.unstubAllGlobals();
    }
  });
});

it("keeps a shared pin above the activity-sorted project", () => {
  const dom = new JSDOM("", { url: "http://localhost/relay/v1/phone/" });
  vi.stubGlobal("window", dom.window);
  vi.stubGlobal("document", dom.window.document);
  vi.stubGlobal("localStorage", dom.window.localStorage);
  dom.window.localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ pins: [orderKey("/one", "Older")] }));
  const document = new JSDOM(sidebarMarkup()).window.document;
  expect(document.querySelector(".dock-pin .dock-name")?.textContent).toBe("Older");
  expect([...document.querySelectorAll(".dock-folder .dock-button:not(.dock-pin) .dock-name")].map((node) => node.textContent)).toEqual(["Newer"]);
  vi.unstubAllGlobals();
});
