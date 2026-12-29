// Browser proof for #2010: the final close matches the last of 200,000 unclosed <x> openers.
//
// Switches:
//   node tests/acceptance/issue-2010-tagged-text-performance.browser.mjs [output-dir]
//     output-dir  where the screenshot and result.json are saved
//   CHROME_PATH=/path/to/chromium  optional; otherwise Playwright's registry install is used
//   KOLLAB_BROWSER_ARTIFACT_DIR  default output directory when no argument is passed
//
// The browser imports the production parser, renders its final tag result, and captures the page.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { createServer } from "vite";

import { launchAcceptanceBrowser } from "../learn-browser-acceptance.mjs";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "../..");
const outputDir = process.argv[2]
  ? path.resolve(process.argv[2])
  : process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-issue-2010-tagged-text-performance");
const screenshot = "issue-2010-tagged-text-performance.png";
const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), "kollab-issue-2010-vite-"));
let server;
let browser;

try {
  server = await createServer({
    configFile: false,
    root: frontendRoot,
    cacheDir,
    optimizeDeps: { noDiscovery: true, include: [] },
    logLevel: "error",
    clearScreen: false,
    server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
  });
  await server.listen();
  const address = server.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");

  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 900, height: 520 }, deviceScaleFactor: 1 });
  const pageErrors = [];
  const consoleErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
  });
  await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/issue-2010-tagged-text-performance.html`, {
    waitUntil: "domcontentloaded",
  });
  await page.waitForFunction(() => document.body.dataset.staged === "true");

  const result = await page.evaluate(() => window.__issue2010Result);
  assert.ok(result, "the browser fixture did not publish the parser result");
  assert.equal(result.openTagCount, 200000);
  assert.equal(result.closeTagCount, 1);
  assert.equal(result.inputLength, 600004);
  assert.equal(result.partCount, 2);
  assert.equal(result.unmatchedPrefixLength, 599997);
  assert.deepEqual(result.finalTag, { name: "x", content: "" });
  assert.ok(result.elapsedMs < 1500, `browser parser took ${result.elapsedMs} ms`);
  assert.equal(await page.locator("[data-issue2010-matched-tag]").textContent(), "Matched <x> tag");
  assert.equal(await page.locator("#result p").textContent(), "Tag content: empty (0 characters)");
  assert.deepEqual(pageErrors, [], "browser page errors");
  assert.deepEqual(consoleErrors, [], "browser console errors");

  await fs.mkdir(outputDir, { recursive: true });
  let screenshotError;
  try {
    await page.screenshot({ path: path.join(outputDir, screenshot) });
  } catch (error) {
    screenshotError = String(error);
    console.warn(`Screenshot missing: ${screenshotError}`);
  }
  await fs.writeFile(
    path.join(outputDir, "result.json"),
    `${JSON.stringify({ ...result, screenshot: screenshotError === undefined ? screenshot : null, ...(screenshotError !== undefined && { screenshotError }) }, null, 2)}\n`,
  );
  console.log(`PASS #2010: final <x> tag rendered after ${result.openTagCount} openers in ${result.elapsedMs} ms; screenshot ${screenshotError === undefined ? screenshot : "missing"}`);
} finally {
  await browser?.close();
  await server?.close();
  await fs.rm(cacheDir, { recursive: true, force: true });
}
