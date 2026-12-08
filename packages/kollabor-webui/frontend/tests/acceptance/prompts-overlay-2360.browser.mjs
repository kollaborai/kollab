import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), clearScreen: false,
  logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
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
    await page.goto(`${origin}/tests/acceptance/prompts-overlay-2360.html`, { waitUntil: "networkidle" });
    const editor = page.getByTestId("prompts-editor");
    await editor.waitFor({ state: "visible" });
    assert.equal(await page.getByTestId("section-content").inputValue(), "Prompt text");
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
    console.log(`${width}px: editor surface and navigation passed`);
    await page.close();
  }
} finally {
  await browser?.close();
  await vite.close();
}
