import { afterEach, describe, expect, it, vi } from "vitest";
import { createPluginLoader, normalizePluginContributes, startPluginRuntime } from "../src/plugins/loader";
import { createPluginRegistry, pluginRegistry } from "../src/plugins/registry";

const rawPlugin = (id: string) => ({
  id,
  name: id,
  kind: "built-in",
  source: "bundled",
  enabled: true,
  state: "ok",
  web: { entry: "web/dist/index.js", style: null, hash: "0123456789abcdef" },
  contributes: { editorPanels: [{ id, label: id }] },
  services: [],
  settings: [],
  uses: [],
  granted: [],
  omitted: {},
});

describe("issue 1673 bundled plugin loader", () => {
  afterEach(() => pluginRegistry.reset());

  it("retains only unique editor panel declarations with usable IDs and labels", () => {
    const normalized = normalizePluginContributes({
      editorPanels: [
        { id: "git", label: "Git" },
        { id: "git", label: "Duplicate" },
        { id: "empty-label", label: "  " },
        { id: "invalid id", label: "Invalid" },
      ],
    }) as unknown as Record<string, unknown>;
    expect(normalized.editorPanels).toEqual([{ id: "git", label: "Git" }]);
  });

  it("keeps one broken built-in bundle from blocking another plugin", async () => {
    const registry = createPluginRegistry();
    const loader = createPluginLoader(registry, {
      list: async () => ({ plugins: [rawPlugin("broken"), rawPlugin("healthy")] }) as never,
      fetchText: async () => "export default function setup() {}",
      importModule: async (url) => {
        if (url.includes("/broken/")) throw new Error("intentional test failure");
        return { default: () => {} };
      },
      api: {
        request: vi.fn(async () => ({ ok: true }) as Response),
        stream: vi.fn(async () => {}),
      },
    });

    await loader.refresh();
    await loader.idle();
    const plugins = registry.getSnapshot().plugins;
    expect(plugins.find((plugin) => plugin.id === "broken")?.status).toBe("failed");
    expect(plugins.find((plugin) => plugin.id === "healthy")?.status).toBe("ready");
    loader.stop();
  });

  it("honors ?plugins=off without listing or importing any plugin code", () => {
    const api = { json: vi.fn(), request: vi.fn(), streamSse: vi.fn() };
    const stop = startPluginRuntime(api as never, { pathname: "/", search: "?plugins=off" });

    expect(pluginRegistry.getSnapshot().off).toBe(true);
    expect(api.json).not.toHaveBeenCalled();
    expect(api.streamSse).not.toHaveBeenCalled();
    stop();
  });
});
