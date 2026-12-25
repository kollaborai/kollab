import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { MENU_CARDS } from "@/components/shell/MenuHoverCard";
import { SidebarProvider } from "@/components/ui/sidebar";

function sidebarMarkup(hiddenCount = 0, busy = false) {
  const hiddenAgents = Array.from({ length: hiddenCount }, (_, index) => ({
    key: `hidden-${index}`,
    label: `Agent ${index}`,
    detail: "Hidden for testing",
  }));
  const props = {
    sessions: [],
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

function parsedSidebar(hiddenCount = 0, busy = false) {
  return new JSDOM(sidebarMarkup(hiddenCount, busy)).window.document;
}

describe("sidebar footer #2003", () => {
  it("keeps the Agents button in the header and removes it from the footer", () => {
    const document = parsedSidebar();
    const header = document.querySelector('[data-sidebar="header"]');
    const footer = document.querySelector('[data-sidebar="footer"]');

    expect(header?.querySelectorAll('button[aria-label="Agents"]')).toHaveLength(1);
    expect(footer?.querySelector('button[aria-label="Agents"]')).toBeNull();
  });

  it("opens Session Options from one header button with the person icon", () => {
    const document = parsedSidebar();
    const header = document.querySelector('[data-sidebar="header"]');
    const options = header?.querySelector('[data-testid="new-session-options"]');

    expect(header?.querySelector('button[aria-label="New Session"]')).toBeNull();
    expect(options?.getAttribute("aria-label")).toBe(MENU_CARDS.sessionOptions.title);
    expect(options?.querySelector("svg.size-4")).not.toBeNull();
    expect(options?.querySelector('[role="status"]')).toBeNull();
  });

  it("shows the metaball loader in the Session Options trigger while busy", () => {
    const document = parsedSidebar(0, true);
    const options = document.querySelector('[data-sidebar="header"] [data-testid="new-session-options"]');

    expect(options?.getAttribute("aria-label")).toBe(MENU_CARDS.sessionOptions.title);
    expect(options?.querySelector('[role="status"]')).not.toBeNull();
  });

  it("includes the hidden agent count in the Hidden Agents button name", () => {
    const document = parsedSidebar(3);
    const footer = document.querySelector('[data-sidebar="footer"]');

    expect(footer?.querySelector('button[aria-label="Hidden Agents (3)"]')).not.toBeNull();
  });
});
