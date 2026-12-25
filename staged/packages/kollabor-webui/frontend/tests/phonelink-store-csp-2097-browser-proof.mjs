// Serve the packaged store assets with the iOS Tauri CSP and boot the bundled app.
// Run after `KOLLAB_STORE_BUILD=1 npm run build:store` with Playwright Chromium installed.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-csp-2097-proof"),
);
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const loaderHtmlPath = path.join(frontendRoot, "src/phonelink/loader/index.html");
const csp = JSON.parse(
  await readFile(path.join(repoRoot, "desktop/src-tauri/tauri.ios.conf.json"), "utf8"),
).app.security.csp;
assert.equal(typeof csp, "string", "iOS Tauri config must define a CSP");
await mkdir(screenshotDir, { recursive: true });

const virtualPrefix = "\0phonelink-store-csp-2097-proof:";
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
    "export class AppRefused extends Error {}\nexport async function verifyFile() {}\nexport async function verifyManifest(manifest) { return manifest; }",
  ],
  [
    `${virtualPrefix}phone-transport`,
    `export async function phoneIdentity() { return { host: "${"3".repeat(64)}" }; }
export async function hostFingerprint() { return "AB12 CD34"; }
export class PhoneTransport {
  constructor(_identity, onState) { this.onState = onState; }
  async connect() {
    if (window.__kollabPhoneProofHoldConnecting === true) {
      window.__kollabPhoneProofConnectionState = "connecting";
      this.onState("connecting");
      return new Promise(() => {});
    }
    window.__kollabPhoneProofConnectionState = "connected";
    this.onState("connected");
  }
  installFetch() {
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const request = input instanceof Request
        ? new Request(input, init)
        : new Request(new URL(String(input), location.href), init);
      const url = new URL(request.url);
      if (url.origin === location.origin && url.pathname === "/api/config") {
        return Response.json({ engine_url: "/engine", token: "" });
      }
      if (url.origin === location.origin && url.pathname.startsWith("/engine/")) {
        return Response.json({});
      }
      return originalFetch(request);
    };
  }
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
  [".gif", "image/gif"],
  [".html", "text/html; charset=utf-8"],
  [".jpeg", "image/jpeg"],
  [".jpg", "image/jpeg"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
  [".svg", "image/svg+xml"],
  [".ttf", "font/ttf"],
  [".webmanifest", "application/manifest+json; charset=utf-8"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
]);

function mobileAsset(pathname) {
  const topLevelAssets = new Set([
    "/index.html",
    "/app.js",
    "/invite.js",
    "/loader.js",
    "/manifest.webmanifest",
    "/apple-touch-icon.png",
    "/icon-192.png",
    "/icon-512.png",
    "/icon-maskable-512.png",
  ]);
  if (pathname !== "/" && !topLevelAssets.has(pathname) && !pathname.startsWith("/dist/phonelink/app/")) {
    return null;
  }
  const relative = pathname === "/" ? "index.html" : pathname.slice(1);
  const file = path.resolve(mobileRoot, relative);
  return file === mobileRoot || file.startsWith(`${mobileRoot}${path.sep}`) ? file : null;
}

const proofPlugin = {
  name: "phonelink-store-csp-2097-browser-proof",
  enforce: "pre",
  resolveId(source, importer) {
    if (source === "virtual:kollab-changelog") return changelogModule;
    if (source === "/src/phonelink/store-csp-sodium-proof.ts") return `${virtualPrefix}sodium-proof`;
    if (importer?.endsWith("/src/phonelink/loader/main.ts")) {
      return virtualModules.get(source) ?? null;
    }
    return null;
  },
  load(id) {
    if (id === changelogModule) return `export default ${JSON.stringify(canonicalChangelog)};`;
    if (id === `${virtualPrefix}sodium-proof`) {
      return `import sodium from "libsodium-wrappers";
await sodium.ready;
const pair = sodium.crypto_box_keypair();
sodium.memzero(pair.privateKey);
window.__kollabSodiumProofComplete = true;`;
    }
    return sourceForVirtualModule.get(id) ?? null;
  },
  configureServer(server) {
    server.middlewares.use((_request, response, next) => {
      response.setHeader("Content-Security-Policy", csp);
      next();
    });
    server.middlewares.use(async (request, response, next) => {
      let pathname;
      try {
        pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
      } catch {
        response.writeHead(400).end();
        return;
      }

      if (pathname === "/loader.js") {
        const source = 'import("/src/phonelink/loader/main.ts");';
        response.writeHead(200, {
          "Cache-Control": "no-store",
          "Content-Length": String(Buffer.byteLength(source)),
          "Content-Type": "text/javascript; charset=utf-8",
        }).end(source);
        return;
      }

      if (pathname === "/proof.html") {
        const source = await readFile(loaderHtmlPath, "utf8");
        const html = source.replace(
          '<script src="./loader.js"></script>',
          '<script type="module" src="/src/phonelink/loader/main.ts"></script>',
        );
        response.writeHead(200, {
          "Content-Length": String(Buffer.byteLength(html)),
          "Content-Security-Policy": csp,
          "Content-Type": "text/html; charset=utf-8",
        }).end(html);
        return;
      }

      if (pathname === "/sodium-proof.html") {
        const html = '<!doctype html><html><body><script type="module" src="/src/phonelink/store-csp-sodium-proof.ts"></script></body></html>';
        response.writeHead(200, {
          "Content-Length": String(Buffer.byteLength(html)),
          "Content-Security-Policy": csp,
          "Content-Type": "text/html; charset=utf-8",
        }).end(html);
        return;
      }

      const file = mobileAsset(pathname);
      if (!file) return next();
      try {
        const body = await readFile(file);
        response.writeHead(200, {
          "Cache-Control": "no-store",
          "Content-Length": String(body.byteLength),
          "Content-Security-Policy": csp,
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
    const cspConsoleErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => {
      if (
        message.type() === "error" &&
        /content security policy|violates? the following directive/i.test(message.text())
      ) cspConsoleErrors.push(message.text());
    });
    await page.addInitScript(() => {
      localStorage.setItem("kollab.phone.ai-consent", "1"); // asked before the link screen (#3380)
      window.__kollabPolicyViolations = [];
      window.addEventListener("securitypolicyviolation", (event) => {
        window.__kollabPolicyViolations.push({
          blockedURI: event.blockedURI,
          directive: event.effectiveDirective,
          disposition: event.disposition,
        });
      });
    });

    const origin = `http://127.0.0.1:${address.port}`;
    await page.goto(`${origin}/sodium-proof.html`, { waitUntil: "load" });
    await page.waitForFunction(() => window.__kollabSodiumProofComplete === true, null, { timeout: 10_000 });
    assert.deepEqual(await page.evaluate(() => window.__kollabPolicyViolations), [],
      "real libsodium WebAssembly was blocked by the shipped iOS CSP");

    await page.goto(`${origin}/index.html`, { waitUntil: "load" });
    // The store build opens on the pair-or-demo choice (#2148); Pair a Computer leads to the link screen.
    const bundledStartScreen = await page.locator("#app main").innerText();
    assert.match(bundledStartScreen, /Try the Demo/i, "built mobile entry did not render its start screen");
    await page.getByRole("button", { name: "Pair a Computer" }).click();
    const bundledLinkScreen = await page.locator("#app main").innerText();
    assert.match(bundledLinkScreen, /scan its QR code/i, "built mobile entry did not render its link screen");
    await page.getByRole("button", { name: "Paste Link Instead" }).click();
    const linkFontSize = await page.locator("#app textarea").evaluate((field) => Number.parseFloat(getComputedStyle(field).fontSize));
    assert.ok(linkFontSize >= 16, `pasted-link field is ${linkFontSize}px; focusing it can zoom the page`);
    const entryViolations = await page.evaluate(() => window.__kollabPolicyViolations);
    assert.deepEqual(entryViolations, [], "built mobile entry triggered a securitypolicyviolation event");

    // Stage the loader from source so this proof does not need a generated store loader asset.
    const host = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a";
    const invite = new URLSearchParams({
      v: "1", id: "b".repeat(32), room: "c".repeat(64), host, expires: String(Math.floor(Date.now() / 1000) + 300),
    });
    const pairingLink = `https://pairing.example/relay/v1/phone/#${invite}`;
    const capturePairing = async (label) => {
      await page.evaluate(() => {
        Object.defineProperty(navigator, "onLine", { configurable: true, value: false });
        window.__kollabPhoneProofHoldConnecting = true;
      });
      await page.locator("#app textarea").fill(pairingLink);
      await page.getByRole("button", { name: "Link This Phone" }).click();
      const pairing = page.locator("#kollab-phone-shell main");
      await pairing.waitFor({ state: "visible", timeout: 15_000 }).catch(async (error) => {
        const body = await page.locator("body").innerText().catch(() => "");
        const shell = await page.evaluate(() => {
          const element = document.getElementById("kollab-phone-shell");
          const main = element?.querySelector("main");
          return {
            html: element?.innerHTML,
            shell: element && getComputedStyle(element).display,
            main: main && getComputedStyle(main).display,
            bounds: main?.getBoundingClientRect().toJSON(),
          };
        });
        throw new Error(`${error.message}; URL: ${page.url()}; screen: ${body.slice(0, 500)}; shell: ${JSON.stringify(shell)}; browser errors: ${pageErrors.join("; ")}`);
      });
      const pairingScreen = await pairing.innerText();
      assert.match(pairingScreen, /Connecting to your Kollab computer/, "a pasted pairing link did not start connecting");
      const screenshot = label === "390"
        ? "phonelink-store-csp-2097-connecting-390.png"
        : `phonelink-store-csp-2097-connecting-${label}.png`;
      await page.screenshot({
        path: path.join(screenshotDir, screenshot),
        animations: "disabled",
        fullPage: true,
      });
      const pairingViolations = await page.evaluate(() => window.__kollabPolicyViolations);
      assert.deepEqual(pairingViolations, [], `the policy blocked pairing: ${pairingScreen.slice(0, 200)}`);
    };

    await page.locator("#app textarea").focus();
    await page.screenshot({
      path: path.join(screenshotDir, "phonelink-store-csp-2097-focus-390-dark.png"),
      animations: "disabled",
      fullPage: true,
    });
    await capturePairing("390");

    await page.setViewportSize({ width: 820, height: 1180 });
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto(`${origin}/index.html?relink=1`, { waitUntil: "load" });
    assert.match(await page.locator("#app main").innerText(), /scan its QR code/i, "mobile link screen did not render at 820px");
    await page.getByRole("button", { name: "Paste Link Instead" }).click();
    await page.locator("#app textarea").focus();
    await page.screenshot({
      path: path.join(screenshotDir, "phonelink-store-csp-2097-focus-820-light.png"),
      animations: "disabled",
      fullPage: true,
    });
    await capturePairing("820-light");

    await page.goto(`${origin}/proof.html`, { waitUntil: "load" });
    await page.waitForFunction(
      () => {
        const root = document.querySelector("#root");
        const script = document.querySelector('script[src="./dist/phonelink/app/phone-app.js"]');
        return window.__kollabPhoneProofConnectionState === "connected" &&
          script?.type === "module" && root?.childElementCount > 0 && !root.hidden;
      },
      null,
      { timeout: 60_000 },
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
        policyViolations: window.__kollabPolicyViolations,
      };
    });

    assert.equal(state.connection, "connected", "The proof transport did not connect");
    assert.equal(state.scriptType, "module", "The bundled phone app was not loaded as a module");
    assert.ok(state.rootChildren > 0 && !state.rootHidden, `Phone app did not render: ${JSON.stringify(state)}`);
    assert.ok(state.rootBounds.width > 0 && state.rootBounds.height > 0, "Rendered phone app has no visible bounds");
    assert.equal(state.shellChildren, 0, `Loader screen remained after app render: ${state.shellText}`);
    assert.doesNotMatch(state.rootText, /did not render|could not start/i);
    assert.deepEqual(state.diagnostics, [], "The loader reported a phone app failure");
    assert.deepEqual(state.policyViolations, [], "bundled phone app triggered a securitypolicyviolation event");
    assert.deepEqual(cspConsoleErrors, [], "Chromium reported a CSP console error during boot");
    assert.deepEqual(pageErrors, [], `Phone app raised a browser error: ${pageErrors.join("; ")}`);
    console.log("PASS: pasted store pairing reached the real loader connecting screen under the iOS CSP; screenshot saved.");
  } finally {
    await context.close();
  }
} finally {
  await browser?.close();
  await server?.close();
}
