// Run with:
//   node tests/phonelink-relink-1967-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Serves the real PhoneLink loader source with only its transport and app-verification
// dependencies replaced. The phone holds a saved copy of the app and its computer never
// answers, which is what a phone sees after its link was removed there (#1967).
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
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-1967-proof"),
);
const virtualPrefix = "\0phonelink-1967-proof:";
const virtualModules = new Map([
  ["../phone-transport", `${virtualPrefix}phone-transport`],
  ["../app-verify", `${virtualPrefix}app-verify`],
]);
const sourceForVirtualModule = new Map([
  [
    `${virtualPrefix}phone-transport`,
    `export async function phoneIdentity() { return { host: "computer.test", approved: true }; }
export async function hostFingerprint() { return "AB12 CD34"; }
export class PhoneTransport {
  constructor(_identity, onState) {
    this.onState = onState;
    window.__kollabPhoneLink1967Transport = this;
  }
  async connect() { throw new Error("Your computer did not answer."); }
  installFetch() {}
  reportDiagnostic() {}
  callPacket() { return Promise.resolve({}); }
}`,
  ],
  [
    `${virtualPrefix}app-verify`,
    `export class AppRefused extends Error {}
export async function verifyManifest(manifest) { return manifest; }
export async function verifyFile() {}`,
  ],
]);

// The saved app: one line that fills the page, standing in for the real phone app.
const savedApp = Array.from(
  gzipSync(
    `const view = document.createElement("p");
view.textContent = "Kollab";
view.style.cssText = "margin:0;padding:24px;font-size:18px";
document.getElementById("root").append(view);`,
  ),
);

/** Runs in the page before the loader: the phone app's hook and its saved app copy. */
function phoneState(appBytes) {
  window.__KOLLAB_APP__ = {
    relink() {
      window.__kollabPhoneLink1967Relinked = true;
    },
  };
  const request = (result) => {
    const pending = { result };
    queueMicrotask(() => pending.onsuccess?.());
    return pending;
  };
  const copy = {
    host: "computer.test",
    manifest: { bundle: "b1", serial: 1, files: [] },
    files: { "phone-app.js.gz": new Uint8Array(appBytes), "phone-app.css": new Uint8Array() },
  };
  const store = { get: () => request(copy), put: () => request(undefined) };
  Object.defineProperty(window, "indexedDB", {
    value: { open: () => request({ transaction: () => ({ objectStore: () => store }) }) },
  });
}

const proofPlugin = {
  name: "phonelink-relink-1967-proof",
  enforce: "pre",
  resolveId(source, importer) {
    if (importer?.endsWith("/src/phonelink/loader/main.ts")) {
      return virtualModules.get(source) ?? null;
    }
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
  root: frontendRoot,
  logLevel: "error",
  define: { __KOLLAB_STORE_BUILD__: "false" },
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

  const captures = [
    { label: "desktop", width: 1280, height: 900 },
    { label: "tablet", width: 820, height: 1180 },
    { label: "phone", width: 390, height: 844 },
    { label: "narrow", width: 320, height: 568 },
  ];
  for (const capture of captures) {
    const context = await browser.newContext({
      viewport: { width: capture.width, height: capture.height },
    });
    try {
      const page = await context.newPage();
      await page.addInitScript(phoneState, savedApp);
      await page.goto(`http://127.0.0.1:${address.port}/`, { waitUntil: "networkidle" });
      await page.getByRole("status").waitFor();
      assert.match(
        await page.getByRole("status").innerText(),
        /^Reconnecting to your computer/,
        "the saved app should open with the reconnect bar",
      );
      const scan = page.getByRole("button", { name: "Scan QR Code" });
      await scan.waitFor();
      const box = await scan.boundingBox();
      assert.ok(box && box.height >= 44, "Scan QR Code needs a 44px touch target");
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      assert.equal(overflow, false, `${capture.label} layout should not overflow horizontally`);
      const screenshot = `phonelink-relink-${capture.label}.png`;
      await page.screenshot({ path: path.join(screenshotDir, screenshot) });

      await scan.click();
      assert.equal(
        await page.evaluate(() => window.__kollabPhoneLink1967Relinked),
        true,
        "Scan QR Code should open the phone app's link screen",
      );
      console.log(`${capture.label}: reconnect bar offers Scan QR Code (${screenshot})`);
    } finally {
      await context.close();
    }
  }
  console.log(`PASS #1967: ${captures.length} screenshots saved in ${screenshotDir}`);
} finally {
  await browser?.close();
  await server.close();
}
