// Built App proof for #2750: a first-run guide acknowledges the bundled release.
// Usage: node tests/issue-2750-first-run-whats-new-browser-acceptance.mjs <capture-directory>
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchAcceptanceBrowser, makeFixtures } from "./learn-browser-acceptance.mjs";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dist = path.join(frontend, "dist");
const output = path.resolve(process.argv[2] ?? path.join(dist, "issue-2750-proof"));
mkdirSync(output, { recursive: true });
const origin = "http://kollab.test";
const setupKey = "kollab.setup-guide.v1";
const seenKey = "kollab.whats-new.v1";
const version = JSON.parse(readFileSync(path.join(frontend, "package.json"), "utf8")).version;
const markdown = `# Changelog\n## [${version}] - 2026-12-12\n### Added\n- A new feature.\n## [0.31.0] - 2026-11-14\n### Added\n- Previous feature.\n`;
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };

const browser = await launchAcceptanceBrowser();
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
  await context.addInitScript(({ setupKey, seenKey }) => {
    if (localStorage.getItem("proof.initialized")) return;
    localStorage.setItem("proof.initialized", "true");
    localStorage.removeItem(setupKey);
    localStorage.removeItem(seenKey);
  }, { setupKey, seenKey });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.routeWebSocket(/.*/, (socket) => socket.close());
  const fixtures = makeFixtures({ poolEntries: [] });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (["fetch", "xhr"].includes(route.request().resourceType())) {
      const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
      if (endpoint === "/sessions") {
        return route.fulfill({
          contentType: "application/json",
          body: JSON.stringify({
            sessions: [],
            network: { device: "fresh-install", folder: "", live: false, remote: [], contacts: [], networks: [] },
            offline: [],
            hidden: [],
          }),
        });
      }
      if (endpoint.startsWith("/profiles")) {
        return route.fulfill({
          contentType: "application/json",
          body: JSON.stringify({ active: "default", profiles: [{ name: "default", provider: "auto" }] }),
        });
      }
      if (endpoint.startsWith("/agents")) {
        return route.fulfill({
          contentType: "application/json",
          body: JSON.stringify({ agents: [], live: [], active: [], available: [] }),
        });
      }
      return fixtures.respond(route);
    }
    if (url.origin !== origin) return route.abort();
    if (/kollab-changelog[^/]*\.js$/.test(url.pathname)) {
      return route.fulfill({ contentType: "text/javascript", body: `export default ${JSON.stringify(markdown)};` });
    }
    const relative = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    const file = path.resolve(dist, relative);
    if (!file.startsWith(`${dist}${path.sep}`)) return route.abort();
    try {
      return route.fulfill({ contentType: types[path.extname(file)] ?? "application/octet-stream", body: readFileSync(file) });
    } catch {
      return route.abort();
    }
  });

  await page.goto(origin, { waitUntil: "networkidle" });
  await page.getByRole("dialog", { name: "Welcome to Kollab", exact: true }).waitFor();
  assert.equal(await page.getByRole("dialog", { name: `What’s New in ${version}`, exact: true }).count(), 0);
  await page.getByRole("button", { name: "Skip setup", exact: true }).click();
  await page.getByRole("dialog", { name: "Welcome to Kollab", exact: true }).waitFor({ state: "hidden" });
  await page.waitForFunction(({ seenKey, version }) => {
    return localStorage.getItem(seenKey) === JSON.stringify({ seenVersion: version });
  }, { seenKey, version });
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("dialog", { name: "Welcome to Kollab", exact: true }).waitFor({ state: "hidden" });
  assert.equal(await page.getByRole("dialog", { name: `What’s New in ${version}`, exact: true }).count(), 0);
  assert.deepEqual(errors, []);
  await page.screenshot({ path: path.join(output, "first-run-whats-new-suppressed.png") });
  console.log(`Issue #2750 built-App proof passed: first-run close records ${version}; reload keeps What's New closed. Screenshot: first-run-whats-new-suppressed.png`);
  await context.close();
} finally {
  await browser.close();
}
