// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { CronJobsPanel } from "@/components/panels/CronJobsPanel";
import { PluginsSettings } from "@/plugins/settings";
import { createPluginLoader } from "@/plugins/loader";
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

const entry = (id: string): PluginEntry => ({
  id,
  name: id,
  kind: "installed",
  enabled: true,
  shadowed: false,
  state: "ok",
  error: null,
  web: null,
  contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] },
  services: [],
  omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
  settings: [],
});

async function renderPlugins(entries: PluginEntry[]) {
  const loader = createPluginLoader(pluginRegistry, {
    list: async () => ({ plugins: entries as PluginInventoryResponse["plugins"] }),
    importModule: async () => ({}),
    fetchText: async () => "",
    loadCode: false,
    api: { request: async () => new Response(), stream: async () => {} },
  });
  await loader.refresh();
  await act(async () => root.render(<PluginsSettings api={{} as EngineApi} />));
}

describe("settings pages match the design files, round 3 (#2038)", () => {
  it("keeps the plugins empty state inside its shaded box and uses a ghost Add Plugin button", async () => {
    await renderPlugins([]);

    const emptyState = [...host.querySelectorAll("p")].find((node) => node.textContent === "No plugins yet.");
    expect(emptyState?.className).toContain("rounded-xl");
    expect(emptyState?.className).toContain("bg-foreground/[0.035]");

    const add = [...host.querySelectorAll("button")].find((button) => button.textContent?.trim() === "Add Plugin");
    expect(add?.dataset.variant).toBe("ghost");
  });

  it("uses the design row height for plugin entries", async () => {
    await renderPlugins([entry("sample-addon")]);

    const row = host.querySelector('button[aria-label="sample-addon"]');
    expect(row?.className).toContain("min-h-8");
  });

  it("uses the design heading and shaded cron empty state", async () => {
    const api = {
      listSchedules: async () => ({ schedules: [], file: "~/.kollab/schedules.json" }),
      listHubCronJobs: async () => ({ jobs: [], count: 0, agents_responded: [], agents_unavailable: [], agents_errors: {} }),
    } as unknown as EngineApi;
    await act(async () => root.render(<CronJobsPanel api={api} />));
    await act(async () => {});

    const heading = [...host.querySelectorAll("h2")].find((node) => node.textContent === "Agent Cron Jobs");
    expect(heading?.className).toContain("text-sm");
    expect(heading?.className).toContain("font-semibold");

    const emptyState = [...host.querySelectorAll("p")].find((node) => node.textContent === "No scheduled jobs");
    expect(emptyState?.parentElement?.className).not.toContain("border");
    expect(emptyState?.parentElement?.className).toContain("bg-foreground/[0.035]");
  });
});
