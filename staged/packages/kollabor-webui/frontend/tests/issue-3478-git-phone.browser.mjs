// Build the demo with npm run build:store -- --outDir dist/issue-3478-store, then run:
// node tests/issue-3478-git-phone.browser.mjs <screenshot-directory>
// Serves the demo through browser interception; no engine or web server is started.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build as buildFixture } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobile = path.resolve(root, "../../../desktop/mobile");
const build = path.join(root, "dist/issue-3478-store");
const shots = path.resolve(process.argv[2] ?? "dist/issue-3478-shots");
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".png": "image/png", ".webmanifest": "application/manifest+json" };
await mkdir(shots, { recursive: true });
const browser = await chromium.launch({ ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
try {
  for (const phone of [true, false]) {
    const context = await browser.newContext({ viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 800 }, isMobile: phone, hasTouch: phone, colorScheme: "dark" });
    const page = await context.newPage();
    page.setDefaultTimeout(30000);
    await page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.origin !== "https://demo.example.test") return route.abort();
      const name = decodeURIComponent(url.pathname).replace(/^\/+/, "");
      if (name.includes("..")) return route.abort();
      const body = await readFile(path.join(build, name)).catch(() => readFile(path.join(mobile, name)).catch(() => null));
      return body ? route.fulfill({ body, contentType: types[path.extname(name)] ?? "application/octet-stream" }) : route.fulfill({ status: 404 });
    });
    await page.goto("https://demo.example.test/index.html?demo=1");
    const button = (name) => page.getByRole("button", { name, exact: true }).first();
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    if (await button("Session Controls").isVisible()) await button("Session Controls").click();
    await button("Git").click();
    const file = page.locator('[title="src/reload.py"]');
    await file.waitFor({ state: "visible" });
    const stage = page.getByTitle("Stage file");
    if (phone) assert.equal(await stage.isVisible(), true, "stage action is visible before touch");
    else {
      assert.equal(await stage.isVisible(), false, "stage action is hidden before hover");
      await file.hover();
      assert.equal(await stage.isVisible(), true, "stage action appears on hover");
    }
    await page.screenshot({ path: path.join(shots, phone ? "3478-phone-changes.png" : "3478-desktop-changes.png") });
    if (phone) await file.tap(); else await file.click();
    await page.getByText("reload.py", { exact: true }).first().waitFor({ state: "visible" });
    await page.locator(".monaco-diff-editor").first().waitFor({ state: "visible", timeout: 90000 });
    if (phone) assert.equal(await button("Files sidebar").getAttribute("aria-pressed"), "false");
    else assert.equal(await file.isVisible(), true);
    await page.screenshot({ path: path.join(shots, phone ? "3478-phone-diff.png" : "3478-desktop-diff.png") });
    await context.close();
    console.log(`PASS: ${phone ? "390px touch" : "1280px desktop"} Git changes and selection`);
  }
  // The demo has no stashes or history. Populate the real Git panel separately to
  // check those rows with the same touch interaction and no running web server.
  const fixture = path.join(root, "dist/issue-3478-fixture");
  await buildFixture({ root, configFile: path.join(root, "vite.config.ts"), logLevel: "error", build: { outDir: fixture, emptyOutDir: true, rollupOptions: { input: path.join(root, "tests/acceptance/commit-view.html") } } });
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  let commitRequests = 0;
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== "https://fixture.example.test") return route.abort();
    if (url.pathname === "/api/config") return route.fulfill({ json: { engine_url: url.origin } });
    if (url.pathname === "/sessions/fixture/code/git") {
      const action = route.request().postDataJSON().action;
      let data = {};
      if (action === "status") data = { branch: "main", upstream: null, ahead: 0, behind: 0, files: [] };
      if (action === "list_branches") data = { current: "main", branches: [] };
      if (action === "list_stashes") data = { ok: true, stashes: [{ id: "0", message: "Touch stash", branch: "main", date: "today", commitHash: "a".repeat(40) }] };
      if (action === "log") data = { entries: [{ hash: "c".repeat(40), shortHash: "c0ffee1", message: "Touch commit", author: "Tester", date: "today", refs: "" }] };
      if (action === "show_commit") { commitRequests++; data = { content: "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1 +1 @@\n-old\n+new" }; }
      return route.fulfill({ json: { success: true, data } });
    }
    const name = decodeURIComponent(url.pathname).replace(/^\/+/, "");
    if (name.includes("..")) return route.abort();
    let body = await readFile(path.join(fixture, name)).catch(() => null);
    if (body && name.endsWith(".html")) body = Buffer.from(body.toString().replace("<head>", '<head><meta name="viewport" content="width=device-width, initial-scale=1">'));
    return body ? route.fulfill({ body, contentType: types[path.extname(name)] ?? "application/octet-stream" }) : route.fulfill({ status: 404 });
  });
  await page.goto("https://fixture.example.test/tests/acceptance/commit-view.html");
  await page.getByRole("button", { name: "Stashes", exact: true }).tap();
  const apply = page.getByRole("button", { name: "Apply Touch stash" });
  await apply.waitFor({ state: "visible" });
  await apply.tap();
  await page.getByRole("dialog").waitFor({ state: "visible" });
  await page.screenshot({ path: path.join(shots, "3478-phone-stash.png") });
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).tap();
  await page.getByRole("button", { name: "Log", exact: true }).tap();
  const response = page.waitForResponse((result) => new URL(result.url()).pathname.endsWith("/code/git") && result.request().postDataJSON().action === "show_commit");
  await page.getByTitle("Open commit diff").tap();
  await response;
  assert.equal(commitRequests, 1, "one tap requests the commit diff once");
  await page.screenshot({ path: path.join(shots, "3478-phone-log.png") });
  await context.close();
  console.log("PASS: populated Stashes and Log rows respond to one touch");
} finally {
  await browser.close();
}
