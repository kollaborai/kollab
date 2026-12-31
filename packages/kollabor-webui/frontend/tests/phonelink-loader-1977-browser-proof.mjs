// Run after `npm run build` with:
//   node tests/phonelink-loader-1977-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Serves the real PhoneLink loader source with only its transport and app-verification
// dependencies replaced, so this proof reaches download progress and a lost reply without a live computer.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const loaderHtmlPath = path.join(frontendRoot, "src/phonelink/loader/index.html");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-1977-proof"),
);
const loaderEntry = "/src/phonelink/loader/main.ts";
const virtualPrefix = "\0phonelink-1977-proof:";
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
const source = new TextEncoder().encode("document.getElementById('root').innerHTML = '<p>App loaded</p>';");
const packed = new Response(new Blob([source]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
let requests = 0;
export class PhoneTransport {
  async connect() {}
  async fetch(path) {
    const bytes = new Uint8Array(await packed);
    if (path.endsWith('manifest.json')) return Response.json({bundle:'b', serial:1, files:[{name:'phone-app.js.gz', size:bytes.length},{name:'phone-app.css',size:2}]});
    if (path.endsWith('.css')) return new Response('{}');
    requests++;
    let reads = 0;
    return new Response(new ReadableStream({ async pull(controller) {
      if (reads++ === 0) controller.enqueue(bytes.slice(0, Math.floor(bytes.length / 2)));
      else if (requests === 1) { await new Promise(resolve => { window.resumeDownload = resolve; }); controller.error(new Error('reply timed out')); }
      else { controller.enqueue(bytes.slice(Math.floor(bytes.length / 2))); controller.close(); }
    } }));
  }
  installFetch() {}
  reportDiagnostic() {}
  callPacket() { return Promise.resolve({}); }
}` ,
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
  name: "phonelink-loader-1977-proof",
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

  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  try {
    const page = await context.newPage();
    await page.goto(`http://127.0.0.1:${address.port}/`, { waitUntil: "networkidle" });
    await page.waitForFunction(() => Boolean(window.resumeDownload));
    const status = page.getByRole("status");
    assert.match(await status.innerText(), /Getting Kollab from your computer… [1-9][0-9]?%/);
    await page.screenshot({ path: path.join(screenshotDir, "phonelink-download-progress-1977.png") });
    await page.evaluate(() => window.resumeDownload());
    await page.getByText("App loaded").waitFor();
    console.log("PASS: download progress shown and app loaded after a lost reply (phonelink-download-progress-1977.png)");
  } finally {
    await context.close();
  }
} finally {
  await browser?.close();
  await server.close();
}
