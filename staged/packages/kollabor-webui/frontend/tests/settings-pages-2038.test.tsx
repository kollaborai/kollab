// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelWizard } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { SchedulesSection } from "@/components/panels/SchedulesPanel";
import { WizardSteps } from "@/components/panels/WizardSteps";
import { TooltipProvider } from "@/components/ui/tooltip";
import { createPluginLoader } from "@/plugins/loader";
import { PluginsSettings } from "@/plugins/settings";
import { pluginRegistry } from "@/plugins/registry";
import type { PluginEntry, PluginInventoryResponse } from "@/plugins/sdk";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe("settings pages follow the approved design (#2038)", () => {
  it("renders PhoneLink as one ordered list of three steps without a second heading", async () => {
    vi.stubGlobal("window", { location: { pathname: "/settings" }, setInterval, clearInterval, setTimeout, clearTimeout });
    const api = { phoneLinkState: async () => ({ state: "ready", message: "", phones: [] }) } as unknown as EngineApi;
    await act(async () => {
      root.render(<TooltipProvider><PhoneLinkPanel api={api} onOpenNetwork={() => {}} /></TooltipProvider>);
    });

    const list = host.querySelector("ol");
    expect(list?.querySelectorAll(":scope > li")).toHaveLength(3);
    expect([...list!.querySelectorAll("h4")].map((heading) => heading.textContent)).toEqual([
      "Create a QR Code", "Approve Your Phone", "Open Kollab",
    ]);
    expect(host.querySelector("h3")?.textContent).not.toBe("PhoneLink");
  });

  it("shows plugin kind labels and each plugin's On/Off state in its row", async () => {
    const entry = (id: string, kind: "installed" | "built-in", enabled: boolean) => ({
      id, name: id, kind, enabled, shadowed: false, state: enabled ? "ok" : "off", error: null, web: null,
      contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] }, services: [],
      omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 }, settings: [],
    }) as PluginEntry;
    const entries = [entry("stopped-addon", "installed", false), entry("core", "built-in", true)];
    const loader = createPluginLoader(pluginRegistry, {
      list: async () => ({ plugins: entries as PluginInventoryResponse["plugins"] }),
      importModule: async () => ({}), fetchText: async () => "", loadCode: false,
      api: { request: async () => new Response(), stream: async () => {} },
    });
    await loader.refresh();
    vi.stubGlobal("window", { location: { pathname: "/settings" }, setInterval, clearInterval, setTimeout, clearTimeout, matchMedia: () => ({ matches: false }) });
    await act(async () => root.render(<PluginsSettings api={{} as EngineApi} />));

    const groupHeadings = [...host.querySelectorAll("h2")];
    expect(groupHeadings.map((heading) => heading.textContent)).toContain("Installed");
    expect(groupHeadings.map((heading) => heading.textContent)).toContain("Built In");
    expect(groupHeadings.find((heading) => heading.textContent === "Installed")?.className).toContain("uppercase");
    expect(groupHeadings.find((heading) => heading.textContent === "Built In")?.className).toContain("uppercase");
    const installed = [...host.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === "stopped-addon");
    const builtin = [...host.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === "core");
    expect(installed?.textContent).toContain("Off");
    expect(builtin?.textContent).toContain("On");
  });

  it("shows Prompt Schedules with an icon-only Refresh button", async () => {
    const api = { listSchedules: async () => ({ schedules: [], file: "~/.kollab/schedules.json" }) } as unknown as EngineApi;
    await act(async () => root.render(<SchedulesSection api={api} />));
    await act(async () => {});

    expect(host.textContent).toContain("Prompt Schedules");
    const refresh = host.querySelector('button[aria-label="Refresh schedules"]');
    expect(refresh).toBeTruthy();
    expect(refresh?.textContent?.trim()).toBe("");
  });

  it("shows four setup step segments", () => {
    const panel = {
      panel: "setup", kind: "wizard", title: "Setup", steps: [
        { id: "one", title: "One", fields: [] }, { id: "two", title: "Two", fields: [] },
        { id: "three", title: "Three", fields: [] }, { id: "four", title: "Four", fields: [] },
      ], actions: [],
    } as unknown as PanelWizard;
    act(() => root.render(<WizardSteps panel={panel} draft={{}} step={0} errors={{}} busy={false} onDraftChange={() => {}} onStepChange={() => {}} onAction={() => {}} />));

    expect(host.querySelector('[aria-hidden="true"]')?.children).toHaveLength(4);
  });
});
