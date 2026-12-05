import { renderToStaticMarkup } from "react-dom/server";
import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import { AppSidebar } from "@/components/shell/AppSidebar";
import { SidebarProvider } from "@/components/ui/sidebar";

function sidebarMarkup(hiddenCount = 0) {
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
    busy: false,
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

function parsedSidebar(hiddenCount = 0) {
  return new JSDOM(sidebarMarkup(hiddenCount)).window.document;
}

describe("sidebar footer #2003", () => {
  it("keeps the Agents button in the header and removes it from the footer", () => {
    const document = parsedSidebar();
    const header = document.querySelector('[data-sidebar="header"]');
    const footer = document.querySelector('[data-sidebar="footer"]');

    expect(header?.querySelectorAll('button[aria-label="Agents"]')).toHaveLength(1);
    expect(footer?.querySelector('button[aria-label="Agents"]')).toBeNull();
  });

  it("includes the hidden agent count in the Hidden Agents button name", () => {
    const document = parsedSidebar(3);
    const footer = document.querySelector('[data-sidebar="footer"]');

    expect(footer?.querySelector('button[aria-label="Hidden Agents (3)"]')).not.toBeNull();
  });
});
