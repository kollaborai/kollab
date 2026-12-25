// @vitest-environment jsdom
// Issue #3070: the Apps dialog has a Plugins section: installed plugins with their description,
// where they work, and an on/off switch; built-in plugins stay in Settings.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AppRow, AppsPicker, EngineApi } from "@/api";
import { MascotCatalogProvider } from "@/components/agents/mascot-catalog";
import { AppsDialog } from "@/components/apps/AppsDialog";
import { createPluginLoader } from "@/plugins/loader";
import { pluginRegistry } from "@/plugins/registry";
import type { PluginEntry, PluginInventoryResponse } from "@/plugins/sdk";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

const CATALOG = { catalogRevision: "a".repeat(64), errors: [], items: [] };

function row(id: string, kind: AppRow["kind"], label: string): AppRow {
  return {
    id: `${kind}:${id}`, label, detail: `${label} for tests.`, group: kind, kind, state: "available",
    publisher: "Test", homepage: "https://example.com", icon: null, tags: [], note: "",
    badges: [kind === "mcp" ? "MCP" : kind === "cli" ? "CLI" : "Skill"], preview: "", actions: ["add"],
  };
}

function picker(): AppsPicker {
  return {
    panel: "apps", kind: "picker", title: "Apps",
    rows: [row("github", "mcp", "GitHub"), row("docker", "cli", "Docker"), row("notes", "skill", "Notes")],
    sections: [
      { id: "mcp", title: "MCP Servers", ids: ["mcp:github"] },
      { id: "cli", title: "CLI Tools", ids: ["cli:docker"] },
      { id: "your-skills", title: "Your Skills", ids: ["skill:notes"] },
    ],
    row_actions: [{ id: "add", label: "Add" }],
  } as AppsPicker;
}

const entry = (id: string, name: string, extra: Record<string, unknown> = {}): PluginEntry => ({
  id, name, kind: "installed", enabled: true, shadowed: false, state: "ok", error: null, web: null,
  contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] },
  services: [],
  omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
  settings: [],
  ...extra,
} as PluginEntry);

let host: HTMLDivElement;
let root: Root;

function createApi() {
  return {
    getMascotCatalog: vi.fn().mockResolvedValue(CATALOG),
    getPanel: vi.fn().mockResolvedValue(picker()),
    panelAction: vi.fn(),
    json: vi.fn().mockResolvedValue({}),
  };
}

async function render(entries: PluginEntry[], onManagePlugins = vi.fn()) {
  const loader = createPluginLoader(pluginRegistry, {
    list: async () => ({ plugins: entries as PluginInventoryResponse["plugins"] }),
    importModule: async () => ({}),
    fetchText: async () => "",
    loadCode: false,
    api: { request: async () => new Response(), stream: async () => {} },
  });
  await loader.refresh();
  const api = createApi();
  await act(async () => {
    root.render(
      <MascotCatalogProvider api={api as unknown as EngineApi}>
        <AppsDialog api={api as unknown as EngineApi} sessionId="s" open onOpenChange={() => {}} onManagePlugins={onManagePlugins} />
      </MascotCatalogProvider>,
    );
  });
  await act(async () => {});
  return { api, onManagePlugins };
}

const section = () => document.body.querySelector<HTMLElement>("section[aria-labelledby='apps-plugins']");

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Apps dialog Plugins section (#3070)", () => {
  it("lists an installed plugin with its description, where it works and a switch", async () => {
    await render([entry("pr-chain", "PR Chain", { description: "Takes pull requests through review.", surface: "both" })]);
    const plugins = section();
    expect(plugins?.querySelector("h3")?.textContent).toBe("Plugins");
    expect(plugins?.textContent).toContain("PR Chain");
    expect(plugins?.textContent).toContain("Takes pull requests through review.");
    expect(plugins?.textContent).toContain("Works In: Terminal and web UI");
    expect(plugins?.querySelector("[role=switch][aria-label='PR Chain enabled']")).not.toBeNull();
  });

  it("sits after CLI Tools and before the skill sections", async () => {
    await render([entry("pr-chain", "PR Chain")]);
    const titles = [...document.body.querySelectorAll("h3")].map((node) => node.textContent);
    expect(titles.indexOf("Plugins")).toBe(titles.indexOf("CLI Tools") + 1);
    expect(titles.indexOf("Plugins")).toBeLessThan(titles.indexOf("Your Skills"));
  });

  it("leaves built-in plugins to Settings and links there", async () => {
    const { onManagePlugins } = await render([
      entry("pr-chain", "PR Chain"),
      entry("deep_thought", "Deep Thought", { kind: "built-in" }),
    ]);
    expect(section()?.textContent).not.toContain("Deep Thought");
    const manage = [...section()!.querySelectorAll("button")].find((b) => b.textContent === "Manage Built In Plugins");
    expect(manage).toBeDefined();
    await act(async () => manage!.click());
    expect(onManagePlugins).toHaveBeenCalledTimes(1);
  });

  it("says so when nothing is installed and still offers Add Plugin", async () => {
    await render([entry("deep_thought", "Deep Thought", { kind: "built-in" })]);
    expect(section()?.textContent).toContain("No plugins installed yet.");
    expect([...section()!.querySelectorAll("button")].some((b) => b.textContent === "Add Plugin")).toBe(true);
  });

  it("opens the same Add Plugin review as Settings", async () => {
    await render([entry("pr-chain", "PR Chain")]);
    const add = [...section()!.querySelectorAll("button")].find((b) => b.textContent === "Add Plugin");
    await act(async () => add!.click());
    await act(async () => {});
    const titles = [...document.body.querySelectorAll("[role=dialog] h2")].map((node) => node.textContent);
    expect(titles).toContain("Add Plugin");
  });

  it("turns a plugin off through the plugin route", async () => {
    const { api } = await render([entry("pr-chain", "PR Chain")]);
    const toggle = () => section()!.querySelector<HTMLElement>("[role=switch][aria-label='PR Chain enabled']")!;
    await act(async () => toggle().click());
    expect(api.json).toHaveBeenCalledWith("/plugins/pr-chain/disable?kind=installed", { method: "POST" });
  });

  it("shows a plugin that failed to load with its state", async () => {
    await render([entry("pr-chain", "PR Chain", { state: "changed-on-disk", error: "Plugin files changed since approval" })]);
    expect(section()?.textContent).toContain("Changed on Disk");
    expect(section()!.querySelector<HTMLElement>("[role=switch]")?.getAttribute("aria-disabled") === "true"
      || (section()!.querySelector("[role=switch]") as HTMLButtonElement | null)?.disabled).toBeTruthy();
  });

  it("filters the plugins with the search box", async () => {
    await render([entry("pr-chain", "PR Chain"), entry("repo-map", "Repo Map", { description: "Shows the folder tree." })]);
    const search = document.body.querySelector<HTMLInputElement>("input[type=search], input[placeholder*='Search']")!;
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => {
      set.call(search, "folder");
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(section()?.textContent).toContain("Repo Map");
    expect(section()?.textContent).not.toContain("PR Chain");
  });
});
