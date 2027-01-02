import { describe, expect, it, vi } from "vitest";
import type { PluginEntry } from "./sdk";
import { createPluginLoader, type LoaderDeps } from "./loader";
import { createPluginRegistry } from "./registry";

const entry = {
  id: "hello", name: "Hello", version: "1.0.0", kind: "installed", enabled: true, state: "ok", error: null,
  web: { entry: "web/dist/index.js", style: "web/dist/index.css", hash: "abc" },
} as unknown as PluginEntry;

function load(ready: Promise<void> | undefined) {
  const registry = createPluginRegistry();
  const remove = vi.fn();
  const loader = createPluginLoader(registry, {
    list: async () => ({ plugins: [entry] }),
    importModule: async () => ({ default: () => {} }),
    fetchText: async () => "export default function plugin() {}",
    addStyle: vi.fn(() => Object.assign(() => remove(), { ready })),
    api: { request: async () => new Response("{}"), stream: () => new Promise<void>(() => {}) },
  } as unknown as LoaderDeps);
  return { loader, status: () => registry.getSnapshot().plugins[0]?.status };
}

describe("a plugin's stylesheet", () => {
  it("arrives before the plugin shows, so nobody sees its page as raw text", async () => {
    let arrive = () => {};
    const { loader, status } = load(new Promise((resolve) => { arrive = resolve; }));
    void loader.refresh();
    await vi.waitFor(() => expect(status()).toBe("loading"));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(status()).toBe("loading");
    arrive();
    await vi.waitFor(() => expect(status()).toBe("ready"));
  });

  it("that never arrives holds the plugin back for 5 s, not forever", async () => {
    vi.useFakeTimers();
    try {
      const { loader, status } = load(new Promise(() => {}));
      void loader.refresh();
      await vi.advanceTimersByTimeAsync(4900);
      expect(status()).toBe("loading");
      await vi.advanceTimersByTimeAsync(200);
      expect(status()).toBe("ready");
    } finally {
      vi.useRealTimers();
    }
  });
});
