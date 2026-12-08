import { act, createElement, useState } from "react";
import { createRoot } from "react-dom/client";
// @ts-expect-error jsdom is a test runtime dependency without bundled declarations.
import { JSDOM } from "jsdom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createPluginLoader, LOAD_TIMEOUT_MS, type LoaderDeps } from "./loader";
import { createPluginRegistry } from "./registry";
import { useRemote, type PluginApi, type PluginEntry } from "./sdk";

const entry: PluginEntry = {
  id: "hello", name: "Hello", kind: "installed", enabled: true, shadowed: false, state: "ok", error: null,
  web: { entry: "web/dist/index.js", style: null, hash: "abc" },
  contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] }, services: [],
  omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
};

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://localhost" });
Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true });

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("issue 2107 plugin cleanup", () => {
  it("stop clears a pending load timeout and aborts its module graph fetch", async () => {
    vi.useFakeTimers();
    const fetchStarted = deferred<void>();
    const pendingFetch = new Promise<string>(() => {});
    let fetchSignal: AbortSignal | undefined;
    const deps: LoaderDeps = {
      list: async () => ({ plugins: [entry] }),
      importModule: async () => ({ default: () => {} }),
      fetchText: async (_url, options) => {
        fetchSignal = options?.signal;
        fetchStarted.resolve();
        return pendingFetch;
      },
      api: {
        request: async () => new Response("{}"),
        stream: async () => new Promise<void>(() => {}),
      },
      timeoutMs: LOAD_TIMEOUT_MS,
    };
    const loader = createPluginLoader(createPluginRegistry(), deps);
    await loader.refresh();
    await fetchStarted.promise;
    expect(vi.getTimerCount()).toBe(1);
    loader.stop();
    expect(vi.getTimerCount()).toBe(0);
    expect(fetchSignal?.aborted).toBe(true);
  });

  it("periodic useApi polling pauses while hidden, avoids overlap, and aborts on unmount", async () => {
    vi.useFakeTimers();
    const calls: AbortSignal[] = [];
    const gate = deferred<unknown>();
    const k = {
      id: "hello",
      api: { get: vi.fn((_path: string, signal?: AbortSignal) => { if (signal) calls.push(signal); return gate.promise; }) },
      events: { on: vi.fn(() => () => {}) },
    } as unknown as PluginApi;
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    function Harness() {
      const [, setCount] = useState(0);
      const remote = useRemote(k, "/count", { everyMs: 1_000 });
      return createElement("button", { onClick: () => { remote.refresh(); setCount((n) => n + 1); } }, "refresh");
    }
    await act(async () => root.render(createElement(Harness)));
    expect(k.api.get).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(3_000); });
    expect(k.api.get).toHaveBeenCalledTimes(1);
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new window.Event("visibilitychange"));
    gate.resolve({ count: 1 });
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
    expect(k.api.get).toHaveBeenCalledTimes(1);
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    document.dispatchEvent(new window.Event("visibilitychange"));
    await act(async () => { await Promise.resolve(); });
    expect(k.api.get).toHaveBeenCalledTimes(2);
    await act(async () => root.unmount());
    expect(calls.every((signal) => signal.aborted)).toBe(true);
  });

  it("keeps App's plugin host effect mount-only", async () => {
    // @ts-expect-error This frontend tsconfig intentionally omits Node ambient types.
    const { readFile } = await import("node:fs/promises");
    const source = await readFile(new URL("../App.tsx", import.meta.url), "utf8");
    expect(source).toMatch(/useEffect\(\(\) =>\s*setPluginHost\([\s\S]*?\),\s*\[\]\);/);
  });
});
