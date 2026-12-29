// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { PluginsSettings } from "@/plugins/settings";
import { createPluginLoader } from "@/plugins/loader";
import { pluginRegistry } from "@/plugins/registry";
import type { PluginEntry, PluginInventoryResponse } from "@/plugins/sdk";
import type { EngineApi } from "@/api";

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
});

const entry = (extra: Partial<PluginEntry> & Record<string, unknown>): PluginEntry => ({
  id: "deep-thought",
  name: "Deep Thought",
  kind: "built-in",
  enabled: false,
  shadowed: false,
  state: "off",
  error: null,
  web: null,
  contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] },
  services: [],
  omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
  settings: [],
  ...extra,
} as PluginEntry);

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

const detail = () => host.querySelector("section[aria-label$='details']") as HTMLElement;

describe("plugin description and surface (#3061)", () => {
  it("shows the description under the name", async () => {
    await renderPlugins([entry({ description: "Asks several reasoning passes in parallel before the main model answers." })]);
    expect(detail().textContent).toContain("Asks several reasoning passes in parallel before the main model answers.");
  });

  it.each([
    ["terminal", "Terminal only"],
    ["web", "Web UI only"],
    ["both", "Terminal and web UI"],
  ])("says where a %s plugin works", async (surface, label) => {
    await renderPlugins([entry({ surface })]);
    expect(detail().textContent).toContain("Works In");
    expect(detail().textContent).toContain(label);
  });

  it("leaves out the Works In line when the plugin does not say", async () => {
    await renderPlugins([entry({ surface: null })]);
    expect(detail().textContent).not.toContain("Works In");
  });

  it("ignores a surface value it does not know", async () => {
    await renderPlugins([entry({ surface: "tui" })]);
    expect(detail().textContent).not.toContain("Works In");
  });
});
