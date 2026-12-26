// Run after `npm run build` with:
//   node tests/phonelink-wake-2056-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// This loads the real PhoneLink loader and PhoneTransport.wake() while replacing
// only the relay connection and probe with a controlled interruption/recovery.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const loaderHtmlPath = path.join(frontendRoot, "src/phonelink/loader/index.html");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-wake-2056-proof"),
);
const globalName = "__kollabPhoneLink2056Proof";
const virtualPrefix = "\0phonelink-wake-2056-proof:";
const virtualModules = new Map([
  ["../phone-transport", `${virtualPrefix}phone-transport`],
  ["../app-verify", `${virtualPrefix}app-verify`],
]);
const sourceForVirtualModule = new Map([
  [
    `${virtualPrefix}phone-transport`,
    `import { PhoneTransport as RealPhoneTransport } from "/src/phonelink/phone-transport.ts";
export async function phoneIdentity() { return { host: "phone-proof.test", id: "${"b".repeat(32)}", approved: true }; }
export async function hostFingerprint() { return "AB12 CD34"; }
export class PhoneTransport extends RealPhoneTransport {
  constructor(identity, onState) {
    super(identity, onState);
    this.proofStats = { connects: 0, wakeCalls: 0, probes: 0, socketCloses: 0 };
    window.${globalName} = { transport: this, stats: this.proofStats };
  }
  async connect() {
    this.proofStats.connects += 1;
    this.onState("connected");
  }
  async fetch() { throw new Error("The proof uses the saved phone app."); }
  installFetch() {}
  callPacket() { return Promise.resolve({}); }
  wake() {
    this.proofStats.wakeCalls += 1;
    return super.wake();
  }
  async request(kind, payload) {
    if (kind !== "phone_diagnostic" || payload?.event !== "wake_probe")
      throw new Error("Unexpected relay request in the proof.");
    this.proofStats.probes += 1;
    throw new Error("Simulated relay interruption during the wake probe.");
  }
  stageRelayInterruption() {
    this.socket = {
      readyState: WebSocket.OPEN,
      close: () => { this.proofStats.socketCloses += 1; },
    };
    this.onState("offline");
  }
}`,
  ],
  [
    `${virtualPrefix}app-verify`,
    `export class AppRefused extends Error {}
export async function verifyManifest(manifest) { return manifest; }
export async function verifyFile() {}`,
  ],
]);

const savedApp = Array.from(
  gzipSync(
    `const view = document.createElement("p");
view.id = "phone-proof-app";
view.textContent = "Your phone workspace is ready";
view.style.cssText = "margin:0;padding:24px;font-size:18px";
document.getElementById("root").append(view);`,
  ),
);

function phoneState(appBytes) {
  window.__KOLLAB_APP__ = { relink() {} };
  const request = (result) => {
    const pending = { result };
    queueMicrotask(() => pending.onsuccess?.());
    return pending;
  };
  const copy = {
    host: "phone-proof.test",
    manifest: { bundle: "proof-bundle", serial: 1, files: [] },
    files: { "phone-app.js.gz": new Uint8Array(appBytes), "phone-app.css": new Uint8Array() },
  };
  const store = { get: () => request(copy), put: () => request(undefined) };
  Object.defineProperty(window, "indexedDB", {
    value: { open: () => request({ transaction: () => ({ objectStore: () => store }) }) },
  });
}

const proofPlugin = {
  name: "phonelink-wake-2056-proof",
  enforce: "pre",
  resolveId(source, importer) {
    if (importer?.endsWith("/src/phonelink/loader/main.ts"))
      return virtualModules.get(source) ?? null;
    return null;
  },
  load(id) {
    return sourceForVirtualModule.get(id) ?? null;
  },
  configureServer(server) {
    server.middlewares.use(async (request, response, next) => {
      if (request.url !== "/") return next();
      const html = (await readFile(loaderHtmlPath, "utf8")).replace(
        '<script src="./loader.js"></script>',
        '<script type="module" src="/src/phonelink/loader/main.ts"></script>',
      );
      response.statusCode = 200;
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end(html);
    });
  },
};

const server = await createServer({
  configFile: false,
  define: { __KOLLAB_STORE_BUILD__: "false" },
  root: frontendRoot,
  logLevel: "error",
  plugins: [proofPlugin],
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
});
let browser;

try {
  await mkdir(screenshotDir, { recursive: true });
  await server.listen();
  const address = server.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });

  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.addInitScript(phoneState, savedApp);
  await page.goto(`http://127.0.0.1:${address.port}/`, { waitUntil: "networkidle" });
  await page.getByText("Your phone workspace is ready").waitFor();
  await page.waitForFunction(() => window.__kollabPhoneLink2056Proof?.stats.connects === 1);

  await page.evaluate(() => window.__kollabPhoneLink2056Proof.transport.stageRelayInterruption());
  const reconnecting = page.getByRole("status");
  await reconnecting.waitFor();
  assert.equal(
    await reconnecting.innerText(),
    "Reconnecting to your computer… Keep Kollab running there.",
    "a relay interruption should leave the saved phone app visible with its reconnect status",
  );
  await page.screenshot({
    path: path.join(screenshotDir, "phonelink-wake-2056-interrupted.png"),
    fullPage: true,
  });

  await page.evaluate(() => {
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("online"));
  });
  await page.waitForFunction(() => {
    const stats = window.__kollabPhoneLink2056Proof?.stats;
    return stats?.connects === 2 && stats.wakeCalls === 2 && stats.probes === 1 && stats.socketCloses === 1;
  });
  await page.getByRole("status").waitFor({ state: "detached" });
  await page.getByText("Your phone workspace is ready").waitFor();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  assert.equal(overflow, false, "the phone recovery screen should not overflow horizontally");
  await page.screenshot({
    path: path.join(screenshotDir, "phonelink-wake-2056-recovered.png"),
    fullPage: true,
  });

  console.log(
    `PASS #2056: visible and online wake events shared one failed relay probe, reconnected immediately, and restored the saved phone app; screenshots saved in ${screenshotDir}`,
  );
} finally {
  await browser?.close();
  await server.close();
}
