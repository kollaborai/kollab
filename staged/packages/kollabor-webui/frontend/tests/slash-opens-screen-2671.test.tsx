// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, SlashCommand } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { panelCommandRequest } from "@/components/panels/panel-model";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: block, DialogDescription: block, DialogFooter: block, DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

// The palette entries the daemon sends: `panel` is the screen the command opens.
const palette: SlashCommand[] = [
  { name: "add-provider", description: "Add a provider connection", panel: "add-provider" },
  { name: "login", description: "Sign in", panel: "add-provider" },
  { name: "agent", description: "Agents", aliases: ["ag"], panel: "agents" },
  { name: "providers", description: "Providers", panel: "providers" },
  { name: "profiles", description: "Profiles", aliases: ["llm"], panel: "profiles" },
  { name: "mcp", description: "MCP", panel: "apps" },
  { name: "updates", description: "Updates", aliases: ["changelog"], panel: "updates" },
] as SlashCommand[];

describe("slash commands open their web screen (#2671)", () => {
  it("/add-provider opens Settings > Providers with the Add Provider dialog", () => {
    expect(panelCommandRequest("/add-provider", palette)).toEqual({ tab: "providers", intent: "add_provider" });
    expect(panelCommandRequest("/login", palette)).toEqual({ tab: "providers", intent: "add_provider" });
  });

  it("/agent, /agents and the /ag alias open the Agents screen", () => {
    for (const text of ["/agent", "/agents", "/ag"]) {
      expect(panelCommandRequest(text, palette), text).toEqual({ screen: "agents" });
    }
  });

  it("every other panel command opens its screen", () => {
    for (const text of ["/providers", "/profiles", "/llm"]) {
      expect(panelCommandRequest(text, palette), text).toEqual({ tab: "providers" });
    }
    expect(panelCommandRequest("/mcp", palette)).toEqual({ screen: "apps" });
    expect(panelCommandRequest("/changelog", palette)).toEqual({ screen: "updates" });
  });

  describe("the Providers screen", () => {
    let host: HTMLDivElement;
    let root: Root;
    beforeEach(() => {
      (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
      Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
      host = document.createElement("div");
      document.body.append(host);
      root = createRoot(host);
    });
    afterEach(async () => {
      await act(async () => root.unmount());
      host.remove();
    });
    const dialogTitles = () => [...host.querySelectorAll("h2")].map((title) => title.textContent);
    const api = () => ({
      listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
      listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
      listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
      getJobs: vi.fn().mockResolvedValue({
        default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" },
      }),
    }) as unknown as EngineApi;

    it("opens the Add Provider dialog when /add-provider asks for it", async () => {
      await act(async () => root.render(<Providers api={api()} addProviderRequest={1} />));
      await act(async () => {});
      expect(dialogTitles()).toContain("Add Provider");
    });

    it("stays closed without the request", async () => {
      await act(async () => root.render(<Providers api={api()} />));
      await act(async () => {});
      expect(dialogTitles()).not.toContain("Add Provider");
    });
  });
});
