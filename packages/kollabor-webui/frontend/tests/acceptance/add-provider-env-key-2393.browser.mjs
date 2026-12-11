import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "../..");
const output = "/home/almazan/backups/claude-work/2393-writer/shots";
const widths = [1280, 820, 390];
const themes = ["dark", "light"];
const vite = await createServer({ root: frontendRoot, configFile: path.join(frontendRoot, "vite.config.ts"), logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/add-provider-env-key-2393.html`, { waitUntil: "domcontentloaded" });
  await page.getByLabel("API Key").waitFor();
  await mkdir(output, { recursive: true });
  for (const theme of themes) {
    await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
    for (const enabled of [false, true]) {
      if (enabled !== (await page.getByRole("checkbox").isChecked())) await page.evaluate(() => window.fixtureToggle?.());
      await page.waitForFunction((expected) => document.querySelector('input[type="checkbox"]')?.checked === expected, enabled);
      assert.equal(await page.getByRole("checkbox").isChecked(), enabled);
      assert.equal(await page.getByLabel("API Key").isDisabled(), enabled);
      for (const width of widths) {
        await page.setViewportSize({ width, height: 900 });
        const file = path.join(output, `add-provider-env-key-${enabled ? "checked" : "unchecked"}-${width}-${theme}.png`);
        await page.screenshot({ path: file, fullPage: true });
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(`PASS Add Provider env key screenshots: ${output}`);
} finally {
  await browser?.close();
  await vite.close();
}
