// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { EMPTY_CONTRIBUTIONS, type PluginRecord } from "@/plugins/registry";
import type { PluginApi, PluginEntry } from "@/plugins/sdk";
import {
  matchPluginCommand,
  pluginCommandEntries,
  pluginCommandItems,
  reservedCommandKeys,
} from "@/plugins/composer-commands";
import * as loader from "@/plugins/loader";

const noop = () => null;

function plugin(contributions: Partial<PluginRecord["contributions"]>, slash: string[] = []): PluginRecord {
  const entry = { id: "demo", name: "Demo", web: { entry: "x.js" }, contributes: { slash }, services: [] } as unknown as PluginEntry;
  return {
    id: "demo",
    name: "Demo",
    entry,
    status: "ready",
    error: null,
    retries: 0,
    k: { toast: vi.fn() } as unknown as PluginApi,
    contributions: { ...EMPTY_CONTRIBUTIONS, ...contributions },
  };
}

const page = { id: "gallery", title: "Photo Gallery", tabs: [{ id: "all", label: "All", render: noop }] };
const view = { id: "Side View", label: "Side View", render: noop };
const reserved = reservedCommandKeys([]);

afterEach(() => vi.restoreAllMocks());

describe("plugin pages and views get slash commands (#2677)", () => {
  it("a page `gallery` yields /gallery, and running it opens the page", () => {
    const open = vi.spyOn(loader, "openTarget").mockImplementation(() => {});
    const entries = pluginCommandEntries([plugin({ pages: [page] })], reserved);
    const match = matchPluginCommand("/gallery", entries);
    expect(match?.entry.name).toBe("gallery");
    match!.entry.run("");
    expect(open).toHaveBeenCalledWith("demo", { page: "gallery" });
    const [item] = pluginCommandItems(entries, (name) => name);
    expect(item?.description).toContain("Photo Gallery");
  });

  it("a view yields a slugified command that opens the view", () => {
    const open = vi.spyOn(loader, "openTarget").mockImplementation(() => {});
    const entries = pluginCommandEntries([plugin({ views: [view] })], reserved);
    const match = matchPluginCommand("/side-view", entries);
    expect(match).not.toBeNull();
    match!.entry.run("");
    expect(open).toHaveBeenCalledWith("demo", { view: "Side View" });
  });

  it("a command the plugin declares with the same name wins", () => {
    const open = vi.spyOn(loader, "openTarget").mockImplementation(() => {});
    const own = vi.fn();
    const entries = pluginCommandEntries(
      [plugin({ pages: [page], commands: [{ name: "gallery", description: "Mine", run: own }] }, ["gallery"])],
      reserved,
    );
    expect(entries.filter((entry) => entry.name === "gallery")).toHaveLength(1);
    matchPluginCommand("/gallery", entries)!.entry.run("");
    expect(own).toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
  });

  it("a clash with a built-in keeps the built-in", () => {
    const clash = { ...page, id: "providers" };
    const entries = pluginCommandEntries([plugin({ pages: [clash] })], reserved);
    expect(entries.map((entry) => entry.name)).not.toContain("providers");
  });
});
