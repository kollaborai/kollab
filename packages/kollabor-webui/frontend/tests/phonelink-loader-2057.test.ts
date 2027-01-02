// @vitest-environment jsdom
// Tests for cache-first boot, gzipped phone-app.css.gz, IDB close/oncomplete,
// 5xx non-AppRefused handling, wake() on visibility/online, and PhoneLink plugin no-SSE (#2055-#2057).
import { Blob as NodeBlob } from "node:buffer";
import { DecompressionStream as NodeDecompressionStream } from "node:stream/web";
import { gzipSync } from "node:zlib";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const fake = vi.hoisted(() => ({
  connect: async (): Promise<void> => new Promise(() => {}),
  fetch: async (_path: string): Promise<Response> => new Response("{}"),
  wake: vi.fn(),
  installFetch: vi.fn(() => () => undefined),
  onState: null as ((state: string, code?: string) => void) | null,
  dbCloses: 0,
  txOncompleteWired: false,
}));

vi.mock("../src/phonelink/phone-transport", () => ({
  phoneIdentity: async () => ({ host: "computer.test", approved: true }),
  hostFingerprint: async () => "AB12 CD34",
  PhoneTransport: class {
    constructor(_identity: unknown, onState: (state: string, code?: string) => void) {
      fake.onState = onState;
    }

    connect() {
      return fake.connect();
    }

    fetch(path: string) {
      return fake.fetch(path);
    }

    installFetch() {
      return fake.installFetch();
    }

    wake() {
      fake.wake();
    }

    reportDiagnostic() {}

    callPacket() {
      return Promise.resolve({});
    }
  },
}));

vi.mock("../src/phonelink/app-verify", () => ({
  AppRefused: class AppRefused extends Error {},
  verifyManifest: async (manifest: unknown) => {
    const rec = manifest as { protocol?: string };
    if (rec.protocol !== "kollab-phonelink-app/1") {
      throw new (class extends Error {})("bad manifest");
    }
    return manifest;
  },
  verifyFile: async () => undefined,
}));

vi.mock("../src/phonelink/loader/app-shell", () => ({
  appRelink: () => null,
}));

import { startPluginRuntime } from "../src/plugins/loader";
import type { EngineApi } from "../src/api";

function installMockIdb(storedCopy: unknown) {
  const req = <T,>(result: T) => {
    const pending: { result: T; onsuccess?: () => void; onerror?: () => void } = { result };
    queueMicrotask(() => pending.onsuccess?.());
    return pending;
  };
  const db = {
    close: () => {
      fake.dbCloses += 1;
    },
    transaction: (_name: string, mode?: string) => {
      const tx: {
        oncomplete: (() => void) | null;
        onerror: (() => void) | null;
        onabort: (() => void) | null;
        objectStore: () => { get: () => unknown; put: () => unknown };
      } = {
        oncomplete: null,
        onerror: null,
        onabort: null,
        objectStore: () => ({
          get: () => req(storedCopy),
          put: () => {
            const p = req(undefined);
            if (mode === "readwrite") {
              queueMicrotask(() => {
                fake.txOncompleteWired = typeof tx.oncomplete === "function";
                tx.oncomplete?.();
              });
            }
            return p;
          },
        }),
      };
      return tx;
    },
  };
  vi.stubGlobal("indexedDB", { open: () => req(db) });
}

beforeEach(() => {
  fake.dbCloses = 0;
  fake.txOncompleteWired = false;
  fake.wake.mockReset();
  fake.installFetch.mockClear();
  fake.onState = null;
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal("DecompressionStream", NodeDecompressionStream);
  document.head.innerHTML = "";
  document.body.innerHTML = '<div id="kollab-phone-shell"></div><div id="root"></div>';
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.head.innerHTML = "";
  document.body.innerHTML = "";
});

describe("PhoneLink loader cache-first boot, gzipped CSS, IDB close, and wake (#2056, #2057)", () => {
  it("boots cached app with phone-app.css.gz immediately while connect() is still pending and closes IDB", async () => {
    const cssText = "body { background: #101215; }";
    const jsText = "document.getElementById('root').innerHTML = '<p>ready</p>';";
    const stored = {
      host: "computer.test",
      manifest: { protocol: "kollab-phonelink-app/1", bundle: "b1", serial: 10, files: [] },
      files: {
        "phone-app.js.gz": new Uint8Array(gzipSync(jsText)),
        "phone-app.css.gz": new Uint8Array(gzipSync(cssText)),
      },
    };
    installMockIdb(stored);
    // connect() never resolves -> proves boot does NOT block on connect().
    fake.connect = () => new Promise(() => {});

    // Stub URL.createObjectURL + script execution in jsdom without clobbering the URL constructor.
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-script");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const appendSpy = vi.spyOn(document.head, "append");
    appendSpy.mockImplementation((...nodes: (Node | string)[]) => {
      for (const node of nodes) {
        if (node instanceof HTMLScriptElement) {
          document.getElementById("root")!.innerHTML = "<p>booted-from-cache</p>";
          queueMicrotask(() => node.onload?.(new Event("load")));
        } else if (node instanceof Node) {
          Element.prototype.append.call(document.head, node);
        }
      }
    });

    vi.resetModules();
    await import("../src/phonelink/loader/main");

    await vi.waitFor(() => {
      expect(document.getElementById("root")?.textContent).toBe("booted-from-cache");
    });
    expect(fake.installFetch).toHaveBeenCalledTimes(1);
    expect(document.head.querySelector("style")?.textContent).toBe(cssText);
    expect(fake.dbCloses).toBeGreaterThanOrEqual(1);

    // visibilitychange (visible) and online call transport.wake().
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("online"));
    expect(fake.wake).toHaveBeenCalledTimes(2);
  });

  it("treats HTTP 503 manifest JSON as a transient error rather than AppRefused", async () => {
    vi.useFakeTimers();
    const stored = {
      host: "computer.test",
      manifest: { protocol: "kollab-phonelink-app/1", bundle: "b1", serial: 10, files: [] },
      files: {
        "phone-app.js.gz": new Uint8Array(gzipSync("1")),
        "phone-app.css.gz": new Uint8Array(gzipSync("body{}")),
      },
    };
    installMockIdb(stored);
    fake.connect = async () => undefined;
    const answer = new Response(JSON.stringify({ detail: "engine restarting" }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    });
    const dropped = vi.spyOn(answer.body!, "cancel");
    fake.fetch = async () => answer;

    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(document.head, "append").mockImplementation((...nodes: (Node | string)[]) => {
      for (const node of nodes) {
        if (node instanceof HTMLScriptElement) {
          document.getElementById("root")!.innerHTML = "<p>still-running</p>";
          queueMicrotask(() => node.onload?.(new Event("load")));
        }
      }
    });

    vi.resetModules();
    await import("../src/phonelink/loader/main");

    await vi.waitFor(() => {
      expect(document.getElementById("root")?.textContent).toBe("still-running");
    });
    // The loader drops the answer's body and throws. A made-up minute later, whatever it still had to do is done.
    await vi.waitFor(() => expect(dropped).toHaveBeenCalledTimes(1));
    await vi.advanceTimersByTimeAsync(60_000);
    // Must stay on the non-blocking reconnect banner, never an AppRefused alert screen.
    expect(document.querySelector('[role="alert"]')).toBeNull();
  });
});

describe("startPluginRuntime on PhoneLink skips /plugins/events SSE (#2055)", () => {
  it("lists /plugins once and never opens /plugins/events on /relay/v1/phone/", async () => {
    const json = vi.fn(async () => ({ plugins: [] }));
    const streamSse = vi.fn();
    const api = { json, streamSse, request: vi.fn() } as unknown as EngineApi;

    const stop = startPluginRuntime(api, { pathname: "/relay/v1/phone/", search: "" });
    await vi.waitFor(() => expect(json).toHaveBeenCalledWith("/plugins", { cache: "no-store" }));
    expect(streamSse).not.toHaveBeenCalled();
    stop();
  });
});
