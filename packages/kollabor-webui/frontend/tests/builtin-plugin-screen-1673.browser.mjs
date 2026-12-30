// Build a staged built-in Hello package, load it through the frontend plugin loader, and capture its own page.
// Run from the repo root: node packages/kollabor-webui/frontend/tests/builtin-plugin-screen-1673.browser.mjs <output-folder>
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build, createServer } from "vite";
import { buildBundledPluginAssets } from "../scripts/build-bundled-plugins.mjs";

const testDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(testDir, "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const helloRoot = path.join(repoRoot, "bundles/plugins/hello");
const outputFolder = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-built-in-screen-1673"));
const require = createRequire(path.join(frontendRoot, "package.json"));
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const temporary = mkdtempSync(path.join(os.tmpdir(), "kollab-built-in-screen-1673-"));
const pluginRoot = path.join(temporary, "plugins");
const builtAssets = path.join(temporary, "built-assets");
const stagedHello = path.join(pluginRoot, "hello");
const stagedManifestPath = path.join(stagedHello, "kollab-plugin.json");
let vite;
let browser;
let sourceRequests = 0;
let moduleRequests = 0;
let styleRequests = 0;

function entryFromManifest(manifest, js) {
  return {
    id: manifest.id,
    name: manifest.name,
    version: manifest.version,
    description: manifest.description,
    surface: "both",
    kind: "built-in",
    source: "bundled",
    commit: null,
    enabled: true,
    enable_order: 1,
    shadowed: false,
    state: "ok",
    error: null,
    web: { entry: manifest.web.entry, style: manifest.web.style, hash: createHash("sha256").update(js).digest("hex") },
    contributes: {
      menu: manifest.contributes.menu ?? [],
      views: manifest.contributes.views ?? [],
      pages: manifest.contributes.pages ?? [],
      modals: manifest.contributes.modals ?? [],
      slash: manifest.contributes.slash ?? [],
      renderers: manifest.contributes.renderers ?? [],
      editorPanels: manifest.contributes.editorPanels ?? [],
    },
    services: [],
    settings: [],
    settings_section: null,
    uses: manifest.uses ?? [],
    granted: [],
    omitted: {
      services: 0,
      uses: 0,
      granted: 0,
      settings: 0,
      setting_options: 0,
      option_labels: 0,
      contributions: 0,
    },
  };
}

async function startAssetServer(jsPath, cssPath) {
  const proofPlugin = {
    name: "kollab-built-in-plugin-screen-proof",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const url = new URL(req.url ?? "/", "http://127.0.0.1");
        if (url.pathname === "/plugins/hello/web/index.js") {
          try {
            if (url.searchParams.has("module")) {
              moduleRequests += 1;
              const transformed = await server.transformRequest(`/@fs${jsPath}`);
              if (!transformed) throw new Error("Vite did not transform the staged built-in plugin module.");
              res.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
              res.end(transformed.code);
            } else {
              sourceRequests += 1;
              res.writeHead(200, { "content-type": "text/javascript; charset=utf-8" });
              res.end(readFileSync(jsPath));
            }
          } catch (error) {
            next(error);
          }
          return;
        }
        if (url.pathname === "/plugins/hello/web/index.css") {
          styleRequests += 1;
          res.writeHead(200, { "content-type": "text/css; charset=utf-8" });
          res.end(readFileSync(cssPath));
          return;
        }
        next();
      });
    },
  };

  vite = await createServer({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    plugins: [proofPlugin],
    resolve: {
      alias: {
        "@": path.join(frontendRoot, "src"),
        "@aliimam/icons": path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs"),
        "@kollab/plugin": path.join(frontendRoot, "src/plugins/sdk.ts"),
      },
    },
    cacheDir: path.join(temporary, "vite-cache"),
    optimizeDeps: {
      noDiscovery: true,
      include: ["react", "react-dom/client", "react/jsx-runtime"],
    },
    server: { host: "127.0.0.1", port: 0, strictPort: false, fs: { allow: [frontendRoot, temporary] } },
  });
  await vite.listen();
  const fixtureEntry = "/tests/builtin-plugin-screen-1673.fixture.tsx";
  assert.ok(await vite.transformRequest(fixtureEntry), "Vite transforms the built-in plugin screen fixture");
  await vite.waitForRequestsIdle(fixtureEntry);
  const pluginModuleUrl = `/@fs${jsPath}`;
  assert.ok(await vite.transformRequest(pluginModuleUrl), "Vite transforms the staged built-in plugin module");
  await vite.waitForRequestsIdle(pluginModuleUrl);
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite test server has a TCP address");
  return `http://127.0.0.1:${address.port}`;
}

let exitCode = 0;
try {
  mkdirSync(pluginRoot, { recursive: true });
  cpSync(helloRoot, stagedHello, { recursive: true });
  const manifest = JSON.parse(readFileSync(stagedManifestPath, "utf8"));
  manifest.builtin = true;
  writeFileSync(stagedManifestPath, `${JSON.stringify(manifest, null, 2)}\n`);

  const built = await buildBundledPluginAssets({
    pluginRoot,
    outDir: builtAssets,
    toolchainNodeModules: path.join(frontendRoot, "node_modules"),
    build,
  });
  assert.deepEqual(built, ["hello"], "the staged built-in package builds its web screen");

  const jsPath = path.join(builtAssets, "bundled-plugins/hello/index.js");
  const cssPath = path.join(builtAssets, "bundled-plugins/hello/index.css");
  const js = readFileSync(jsPath);
  const entry = entryFromManifest(manifest, js);
  assert.equal(entry.kind, "built-in");
  assert.equal(manifest.builtin, true);

  const origin = await startAssetServer(jsPath, cssPath);
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) problems.push(message.text());
  });
  await page.addInitScript((pluginEntry) => {
    window.__kollabBuiltinPluginEntry = pluginEntry;
  }, entry);
  await page.goto(`${origin}/tests/builtin-plugin-screen-1673.html`, { waitUntil: "commit" });
  await page.waitForFunction(
    () =>
      Boolean(document.documentElement.dataset.proofError) ||
      document.querySelector('main[aria-label="Hello Page"] h1')?.textContent?.trim() === "Hello Page",
    undefined,
    { timeout: 90_000 },
  );
  const proofError = await page.locator("html").getAttribute("data-proof-error");
  assert.equal(proofError, null, `The built-in plugin screen fixture failed: ${proofError}`);
  await page.locator('main[aria-label="Hello Page"] h1').waitFor({ state: "visible" });
  await page.getByText("This page is provided by the Hello plugin.", { exact: true }).waitFor();
  const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
  assert.ok(widths.scroll <= widths.client, `Hello screen overflows: ${widths.scroll}px in ${widths.client}px`);
  assert.ok(sourceRequests > 0, "the plugin loader reads the staged package entry");
  assert.ok(moduleRequests > 0, "the plugin loader imports the staged built-in module");
  assert.ok(styleRequests > 0, "the plugin loader applies the staged built-in stylesheet");
  assert.deepEqual(problems, [], "the built-in plugin screen has no browser errors");
  mkdirSync(outputFolder, { recursive: true });
  const screenshotPath = path.join(outputFolder, "hello-built-in-screen-1673.png");
  await page.screenshot({ path: screenshotPath, fullPage: true });
  console.log(`Built-in Hello browser proof passed; screenshot: ${screenshotPath}`);
} catch (error) {
  exitCode = 1;
  console.error(error);
} finally {
  await browser?.close();
  await vite?.close();
  rmSync(temporary, { recursive: true, force: true });
}
process.exitCode = exitCode;
