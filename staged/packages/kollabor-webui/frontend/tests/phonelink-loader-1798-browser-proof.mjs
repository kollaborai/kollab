// Run after `npm run build` with:
//   node tests/phonelink-loader-1798-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Serves the real PhoneLink loader source with only its transport and app-verification
// dependencies replaced, so this proof reaches a late transport state without WASM startup.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const loaderHtmlPath = path.join(frontendRoot, "src/phonelink/loader/index.html");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-1798-proof"),
);
const loaderEntry = "/src/phonelink/loader/main.ts";
const virtualPrefix = "\0phonelink-1798-proof:";
const virtualModules = new Map([
  [
    "../phone-transport",
    `${virtualPrefix}phone-transport`,
  ],
  [
    "../app-verify",
    `${virtualPrefix}app-verify`,
  ],
  [
    "./app-shell",
    `${virtualPrefix}app-shell`,
  ],
]);
const sourceForVirtualModule = new Map([
  [
    `${virtualPrefix}phone-transport`,
    `export async function phoneIdentity() { return { host: "computer.test" }; }
export async function hostFingerprint() { return "AB12 CD34"; }
export class PhoneTransport {
  constructor(_identity, onState) {
    this.onState = onState;
    window.__kollabPhoneLink1798Transport = this;
  }
  async connect() { throw new Error("Your computer did not answer."); }
  async fetch() { throw new Error("The proof does not fetch app files."); }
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
  [
    `${virtualPrefix}app-shell`,
    `export function appRelink() { return null; }
export function notifyPhoneAppLinkState() {}
export function setPhoneAppLinkBridge() {}`,
  ],
]);

const proofPlugin = {
  name: "phonelink-loader-1798-proof",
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
        `<script type="module" src="${loaderEntry}"></script>`,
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

  const captures = [
    { label: "desktop", width: 1280, height: 900 },
    { label: "tablet", width: 820, height: 1180 },
    { label: "phone", width: 390, height: 844 },
  ];
  for (const capture of captures) {
    const context = await browser.newContext({
      viewport: { width: capture.width, height: capture.height },
    });
    try {
      const page = await context.newPage();
      await page.goto(`http://127.0.0.1:${address.port}/`, { waitUntil: "networkidle" });
      await page.waitForFunction(() => Boolean(window.__kollabPhoneLink1798Transport));
      await page.getByRole("alert").waitFor();
      assert.equal(
        await page.getByRole("alert").innerText(),
        "Your computer did not answer.",
        "the simulated transport failure should show the loader error",
      );

      await page.evaluate(() => window.__kollabPhoneLink1798Transport.onState("connecting"));
      const lateView = await page.evaluate(() => {
        const alert = document.querySelector('[role="alert"]');
        const retry = Array.from(document.querySelectorAll("button")).find(
          (button) => button.textContent === "Try Again",
        );
        return {
          error: alert?.textContent ?? null,
          retryVisible: Boolean(retry && retry.getClientRects().length),
        };
      });
      assert.equal(
        lateView.error,
        "Your computer did not answer.",
        "a late connecting update must not replace the load error",
      );
      assert.equal(lateView.retryVisible, true, "Try Again must remain visible after the update");
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      assert.equal(overflow, false, `${capture.label} layout should not overflow horizontally`);
      const screenshot = `phonelink-loader-late-transport-${capture.label}.png`;
      await page.screenshot({ path: path.join(screenshotDir, screenshot), fullPage: true });
      console.log(`${capture.label}: late transport update retained the error and Try Again (${screenshot})`);
    } finally {
      await context.close();
    }
  }
  console.log(`PASS #1798: ${captures.length} late-transport screenshots saved in ${screenshotDir}`);
} finally {
  await browser?.close();
  await server.close();
}
