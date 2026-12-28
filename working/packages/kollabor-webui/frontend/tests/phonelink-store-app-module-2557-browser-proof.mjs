// Run with:
//   node tests/phonelink-store-app-module-2557-browser-proof.mjs [screenshot-directory]
// CHROME_PATH selects Chromium; KOLLAB_PHONE_PROOF_NO_SHOTS=1 validates the scene without saving a screenshot.
// It builds the app into temporary storage, then runs the real store loader source with a connected transport.
import assert from "node:assert/strict";
import { access, copyFile, mkdir, mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { build, createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const appRoot = await mkdtemp(path.join(tmpdir(), "kollab-phone-app-module-2557-app-"));
const loaderHtmlPath = path.join(frontendRoot, "src/phonelink/loader/index.html");
const screenshotDir = path.resolve(
  process.argv[2] ?? await mkdtemp(path.join(tmpdir(), "kollab-phone-app-module-2557-shots-")),
);
const captureScreenshots = process.env.KOLLAB_PHONE_PROOF_NO_SHOTS !== "1";
const appUrlPrefix = "/dist/phonelink/app/";

const virtualPrefix = "\0phonelink-store-app-module-2557-proof:";
const changelogModule = `${virtualPrefix}canonical-changelog`;
const canonicalChangelog = await readFile(path.join(repoRoot, "kollabor/updates/CHANGELOG.md"), "utf8");
const virtualModules = new Map([
  ["../app-verify", `${virtualPrefix}app-verify`],
  ["../phone-transport", `${virtualPrefix}phone-transport`],
  ["./app-shell", `${virtualPrefix}app-shell`],
]);
const sourceForVirtualModule = new Map([
  [
    `${virtualPrefix}app-verify`,
    `export class AppRefused extends Error {}
export async function verifyFile() {}
export async function verifyManifest(manifest) { return manifest; }`,
  ],
  [
    `${virtualPrefix}phone-transport`,
    `export async function phoneIdentity() { return { host: "${"3".repeat(64)}" }; }
export async function hostFingerprint() { return "AB12 CD34"; }
export class PhoneTransport {
  constructor(_identity, onState) { this.onState = onState; }
  async connect() {
    window.__kollabPhoneProofConnectionState = "connected";
    this.onState("connected");
  }
  installFetch() {}
  callPacket() { return Promise.resolve({}); }
  reportDiagnostic(event) {
    window.__kollabPhoneProofDiagnostics ??= [];
    window.__kollabPhoneProofDiagnostics.push(event);
  }
}`,
  ],
  [
    `${virtualPrefix}app-shell`,
    `export function appRelink() { return null; }
export function notifyPhoneAppLinkState() {}
export function setPhoneAppLinkBridge() {}`,
  ],
]);

const contentTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
  [".webmanifest", "application/manifest+json; charset=utf-8"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
]);

const proofPlugin = {
  name: "phonelink-store-app-module-2557-browser-proof",
  enforce: "pre",
  resolveId(source, importer) {
    if (source === "virtual:kollab-changelog") return changelogModule;
    if (importer?.endsWith("/src/phonelink/loader/main.ts")) {
      return virtualModules.get(source) ?? null;
    }
    return null;
  },
  load(id) {
    if (id === changelogModule) return `export default ${JSON.stringify(canonicalChangelog)};`;
    return sourceForVirtualModule.get(id) ?? null;
  },
  configureServer(server) {
    server.middlewares.use(async (request, response, next) => {
      let pathname;
      try {
        pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
      } catch {
        response.writeHead(400).end();
        return;
      }

      if (pathname === "/" || pathname === "/index.html") {
        const source = await readFile(loaderHtmlPath, "utf8");
        const html = source.replace(
          '<script src="./loader.js"></script>',
          '<script type="module" src="/src/phonelink/loader/main.ts"></script>',
        );
        response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }).end(html);
        return;
      }

      const isAppAsset = pathname.startsWith(appUrlPrefix);
      const isLoaderAsset = /^\/(?:manifest\.webmanifest|apple-touch-icon\.png|icon-[\w-]+\.png)$/.test(pathname);
      if (!isAppAsset && !isLoaderAsset) return next();

      const root = isAppAsset ? appRoot : mobileRoot;
      const relative = isAppAsset ? pathname.slice(appUrlPrefix.length) : pathname.slice(1);
      const file = path.resolve(root, relative);
      if (file !== root && !file.startsWith(`${root}${path.sep}`)) {
        response.writeHead(403).end();
        return;
      }
      try {
        const body = await readFile(file);
        response.writeHead(200, {
          "Content-Length": String(body.byteLength),
          "Content-Type": contentTypes.get(path.extname(file)) ?? "application/octet-stream",
        });
        response.end(request.method === "HEAD" ? undefined : body);
      } catch {
        response.writeHead(404).end();
      }
    });
  },
};

let server;
let browser;

try {
  const previousStoreBuild = process.env.KOLLAB_STORE_BUILD;
  const previousPhoneOut = process.env.KOLLAB_PHONE_OUT;
  try {
    process.env.KOLLAB_STORE_BUILD = "1";
    process.env.KOLLAB_PHONE_OUT = appRoot;
    await build({ root: frontendRoot, mode: "phone-app" });
  } finally {
    if (previousStoreBuild === undefined) delete process.env.KOLLAB_STORE_BUILD;
    else process.env.KOLLAB_STORE_BUILD = previousStoreBuild;
    if (previousPhoneOut === undefined) delete process.env.KOLLAB_PHONE_OUT;
    else process.env.KOLLAB_PHONE_OUT = previousPhoneOut;
  }

  const generatedAssets = await readdir(appRoot);
  const cssName = generatedAssets.find((name) => name.endsWith(".css"));
  assert.ok(cssName, "The generated phone app did not include its stylesheet");
  if (cssName !== "phone-app.css") {
    await copyFile(path.join(appRoot, cssName), path.join(appRoot, "phone-app.css"));
  }
  for (const asset of ["phone-app.js", "phone-app.css"]) {
    await access(path.join(appRoot, asset));
  }

  server = await createServer({
    configFile: false,
    root: frontendRoot,
    logLevel: "error",
    plugins: [proofPlugin],
    define: { __KOLLAB_STORE_BUILD__: "true" },
    resolve: { alias: { "@": path.join(frontendRoot, "src") } },
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
  });

  if (captureScreenshots) await mkdir(screenshotDir, { recursive: true });
  await server.listen();
  const address = server.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Proof server did not bind a local port");
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });

  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: "dark",
  });
  try {
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.goto(`http://127.0.0.1:${address.port}/index.html`, { waitUntil: "load" });
    await page.waitForFunction(
      () => {
        const root = document.querySelector("#root");
        const script = document.querySelector('script[src="./dist/phonelink/app/phone-app.js"]');
        return window.__kollabPhoneProofConnectionState === "connected" &&
          script?.type === "module" && root?.childElementCount > 0 && !root.hidden;
      },
      null,
      { timeout: 60000 },
    );

    const state = await page.evaluate(() => {
      const root = document.querySelector("#root");
      const shell = document.querySelector("#kollab-phone-shell");
      const script = document.querySelector('script[src="./dist/phonelink/app/phone-app.js"]');
      return {
        connection: window.__kollabPhoneProofConnectionState,
        diagnostics: window.__kollabPhoneProofDiagnostics ?? [],
        scriptType: script?.type,
        rootChildren: root?.childElementCount ?? 0,
        rootHidden: root?.hidden ?? true,
        rootText: root?.innerText.trim().slice(0, 500) ?? "",
        rootBounds: root?.getBoundingClientRect().toJSON(),
        shellText: shell?.innerText.trim() ?? "",
        shellChildren: shell?.childElementCount ?? 0,
      };
    });

    assert.equal(state.connection, "connected", "The proof transport did not connect");
    assert.equal(state.scriptType, "module", "The bundled phone app was not loaded as a module");
    assert.ok(state.rootChildren > 0 && !state.rootHidden, `Phone app did not render: ${JSON.stringify(state)}`);
    assert.ok(state.rootBounds.width > 0 && state.rootBounds.height > 0, "Rendered phone app has no visible bounds");
    assert.equal(state.shellChildren, 0, `Loader screen remained after app render: ${state.shellText}`);
    assert.doesNotMatch(state.rootText, /did not render|could not start/i);
    assert.deepEqual(state.diagnostics, [], "The loader reported a phone app failure");
    assert.deepEqual(pageErrors, [], `Phone app raised a browser error: ${pageErrors.join("; ")}`);

    if (captureScreenshots) {
      await page.screenshot({
        path: path.join(screenshotDir, "phonelink-store-app-module-2557-connected-390.png"),
        animations: "disabled",
      });
    }
    console.log("PASS store phone app rendered from the generated module bundle after connection.");
  } finally {
    await context.close();
  }
} finally {
  await browser?.close();
  await server?.close();
  await rm(appRoot, { recursive: true, force: true });
}
