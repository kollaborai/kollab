// Run after `npm ci`: node tests/issue-2411-top-hat-dark-page.browser.mjs [screenshot folder]
// #2411: isolate the black Top Hat on the dark page so its crown and band rims can be reviewed.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(root, "../../..");
const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const fixturePath = "/tests/issue-2411-top-hat-dark-page.html";
const vite = await createServer({
  root,
  configFile: path.join(root, "vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, fs: { allow: [repoRoot] } },
});
let browser;

try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
  });
  const page = await browser.newPage({
    viewport: { width: 520, height: 440 },
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
  await page.goto(`${origin}${fixturePath}`, { timeout: 60_000 });
  await page.waitForFunction(() => document.documentElement.dataset.topHatFixture === "ready", null, { timeout: 30_000 });

  const topHat = page.locator("[data-top-hat]");
  assert.equal(await topHat.count(), 1, "the fixture should stage one Top Hat");
  const fixture = await topHat.evaluate((figure) => ({
    background: getComputedStyle(document.body).backgroundColor,
    canvas: figure.querySelector("canvas")?.width ?? 0,
  }));
  assert.equal(fixture.background, "rgb(17, 16, 20)", "the Top Hat should be shown on the dark page");
  assert.ok(fixture.canvas > 0, "the Top Hat renderer should mount its canvas");

  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await topHat.screenshot({ path: path.join(outputDir, "issue-2411-top-hat-dark-page.png") });
  }
  assert.deepEqual(errors, []);
  console.log(`PASS: the Top Hat fixture renders on a dark page${outputDir ? `; screenshot saved in ${outputDir}` : ""}.`);
} finally {
  await browser?.close();
  await vite.close();
}
