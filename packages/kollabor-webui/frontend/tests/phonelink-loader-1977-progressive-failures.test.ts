// @vitest-environment jsdom
import { gzipSync } from "node:zlib";
import { afterEach, expect, it, vi } from "vitest";

const fake = vi.hoisted(() => ({
  fetch: async (_path: string): Promise<Response> => new Response(),
  failed: () => {},
}));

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
  verifyFile: async () => {},
}));
vi.mock("../src/phonelink/loader/app-shell", () => ({ appRelink: () => null }));

const expected = new Uint8Array(gzipSync("document.body.dataset.ready = 'yes';"));

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.head.innerHTML = "";
  document.body.innerHTML = "";
});

it("caps retries even when every interrupted response adds bytes", async () => {
  document.body.innerHTML = '<div id="kollab-phone-shell"></div><div id="root"></div>';
  vi.stubGlobal("indexedDB", undefined);
  let requests = 0;
  fake.fetch = async (path) => {
    if (path.endsWith("manifest.json")) return Response.json({ bundle: "b", serial: 1, files: [
      { name: "phone-app.js.gz", size: expected.length }, { name: "phone-app.css", size: 2 },
    ] });
    requests++;
    const prefixSize = Math.min(requests, expected.length);
    let reads = 0;
    return new Response(new ReadableStream({ pull(controller) {
      if (reads++ === 0) controller.enqueue(expected.slice(0, prefixSize));
      else controller.error(new Error("reply timed out"));
    } }));
  };
  const failed = new Promise<void>((resolve) => { fake.failed = resolve; });
  vi.resetModules();
  await import("../src/phonelink/loader/main");
  await failed;
  await Promise.resolve();

  expect(requests).toBe(4);
  expect(document.getElementById("root")?.textContent).toBe("");
  expect(document.querySelector('[role="alert"]')?.textContent).toContain("reply timed out");
});
