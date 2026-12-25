import assert from "node:assert/strict";
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const output = path.resolve(process.argv[2] ?? path.join(process.env.TMPDIR ?? os.tmpdir(), "prompts-overlay-2360-proof"));
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), clearScreen: false,
  cacheDir: fs.mkdtempSync(path.join(os.tmpdir(), "kollab-prompts-overlay-vite-cache-")),
  logLevel: "error", server: { host: "127.0.0.1", port: 0, hmr: false } });
let browser;
try {
  fs.mkdirSync(output, { recursive: true });
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  for (const width of [390, 820, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/*", (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    await page.goto(`${origin}/tests/acceptance/prompts-overlay-2360.html`, { waitUntil: "domcontentloaded" });
    const editor = page.getByTestId("prompts-editor");
    await editor.waitFor({ state: "visible" });
    assert.equal(await page.getByTestId("section-content").inputValue(), "Prompt text");
    assert.ok(await page.locator('[data-testid="section-row"]').count() > 1, "the fixture must render populated sections");
    const screenshot = path.join(output, `prompts-overlay-2360-${width}-dark.png`);
    await page.screenshot({ path: screenshot, animations: "disabled" });
    if (width < 1024) {
      const background = await editor.evaluate((node) => getComputedStyle(node).backgroundColor);
      assert.notEqual(background, "rgba(0, 0, 0, 0)", `transparent editor at ${width}px`);
      await page.getByRole("button", { name: width < 768 ? "Back to sections" : "Close editor" }).click();
      assert.equal(await editor.isVisible(), false, `editor remained open at ${width}px`);
      await page.locator('[data-testid="section-row"][data-key="tool-workflow"]').getByRole("button").click();
      assert.equal(await editor.isVisible(), true, `editor did not reopen at ${width}px`);
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, `overflow at ${width}px`);
    assert.deepEqual(errors, []);
    console.log(`${width}px: editor surface and navigation passed; screenshot ${path.basename(screenshot)}`);
    await page.close();
  }
} finally {
  await browser?.close();
  await vite.close();
  fs.rmSync(vite.config.cacheDir, { recursive: true, force: true });
}
