// @vitest-environment jsdom
import { Blob as NodeBlob } from "node:buffer";
import { DecompressionStream as NodeDecompressionStream } from "node:stream/web";
import { gzipSync } from "node:zlib";
import { afterEach, expect, it, vi } from "vitest";

const fake = vi.hoisted(() => ({ fetch: async (_path: string): Promise<Response> => new Response(), failed: () => {} }));
vi.mock("../src/phonelink/phone-transport", () => ({
  phoneIdentity: async () => ({ host: "computer.test" }),
  hostFingerprint: async () => "AB12",
  PhoneTransport: class {
    connect() { return Promise.resolve(); }
    fetch(path: string) { return fake.fetch(path); }
    installFetch() { return () => undefined; }
    reportDiagnostic() { fake.failed(); }
    callPacket() { return Promise.resolve({}); }
  },
}));
vi.mock("../src/phonelink/app-verify", () => ({
  AppRefused: class extends Error {},
  verifyManifest: async (manifest: unknown) => manifest,
  verifyFile: async (_manifest: unknown, name: string, data: Uint8Array) => {
    if (name === "phone-app.js.gz" && new TextDecoder().decode(data) !== new TextDecoder().decode(expected)) throw new Error("wrong bytes");
  },
}));
vi.mock("../src/phonelink/loader/app-shell", () => ({ appRelink: () => null }));
const expected = new Uint8Array(gzipSync("document.body.dataset.ready = 'yes';"));

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.head.innerHTML = ""; document.body.innerHTML = ""; });

it("loads the app after a middle response is lost", async () => {
  document.body.innerHTML = '<div id="kollab-phone-shell"></div><div id="root"></div>';
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal("DecompressionStream", NodeDecompressionStream);
  vi.stubGlobal("indexedDB", undefined);
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:app");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  vi.spyOn(document.head, "append").mockImplementation((...nodes) => {
    for (const node of nodes) {
      if (node instanceof HTMLScriptElement) {
        document.getElementById("root")!.innerHTML = "<p>App loaded</p>";
        fake.failed();
        queueMicrotask(() => node.onload?.(new Event("load")));
      } else if (node instanceof Node) Element.prototype.append.call(document.head, node);
    }
  });
  let requests = 0;
  fake.fetch = async (path) => {
    if (path.endsWith("manifest.json")) return Response.json({ bundle: "b", serial: 1, files: [
      { name: "phone-app.js.gz", size: expected.length }, { name: "phone-app.css", size: 2 },
    ] });
    if (path.endsWith("phone-app.css")) return new Response("{}");
    requests++;
    let reads = 0;
    return new Response(new ReadableStream({ pull(controller) {
      if (reads++ === 0) controller.enqueue(expected.slice(0, 10));
      else if (requests === 1) controller.error(new Error("reply timed out"));
      else { controller.enqueue(expected.slice(10)); controller.close(); }
    } }));
  };
  const failed = new Promise<void>((resolve) => { fake.failed = resolve; });
  vi.resetModules();
  await import("../src/phonelink/loader/main");
  await failed;
  expect(document.getElementById("root")?.textContent).toBe("App loaded");
  expect(requests).toBe(2);
});
