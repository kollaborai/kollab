import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import type { PluginEntry } from "@/plugins/sdk";
import { AppsPlugins } from "./AppsPlugins";

vi.mock("@/plugins/install", () => ({
  PluginInstallDialog: () => createElement("div", { role: "dialog" }, "Plugin install"),
}));
vi.mock("@/plugins/loader", () => ({
  refreshPlugins: vi.fn(),
  retryPlugin: vi.fn(),
  usePluginInventory: () => ({ entries: [] }),
}));
vi.mock("@/plugins/registry", () => ({ usePlugins: () => ({ plugins: [] }) }));
vi.mock("./AppIcon", () => ({ AppIcon: () => createElement("span", null, "Plugin icon") }));

const entry: PluginEntry = {
  id: "deep-thought",
  name: "Deep Thought",
  kind: "installed",
  enabled: true,
  shadowed: false,
  state: "ok",
  error: null,
  web: null,
  contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] },
  services: [],
  omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
};

describe("issue 3082 phone Apps plugin controls", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("keeps Add Plugin and the enabled switch available in the paired phone route", () => {
    vi.stubGlobal("window", { location: { pathname: "/relay/v1/phone" } });
    const markup = renderToStaticMarkup(
      <AppsPlugins
        api={{ json: vi.fn() } as unknown as EngineApi}
        plugins={{ rows: [entry], show: true, empty: false }}
      />,
    );

    expect(markup).toContain(">Add Plugin</button>");
    expect(markup).toContain('aria-label="Deep Thought enabled"');
    expect(markup).not.toMatch(/aria-label="Deep Thought enabled"[^>]*disabled/);
  });
});
