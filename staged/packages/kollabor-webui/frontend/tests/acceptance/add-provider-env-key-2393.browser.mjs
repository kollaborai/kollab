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
const output = process.argv[2] ?? path.join(frontendRoot, "dist/add-provider-2393-shots");
const widths = [1280, 820, 390];
const themes = ["dark", "light"];
const vite = await createServer({ root: frontendRoot, configFile: path.join(frontendRoot, "vite.config.ts"), logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const errors = [];
  await mkdir(output, { recursive: true });
  for (const theme of themes) {
    for (const enabled of [false, true]) {
      for (const width of widths) {
        const page = await browser.newPage({ viewport: { width, height: 900 } });
        page.on("pageerror", (error) => errors.push(error.message));
        await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/add-provider-env-key-2393.html`, { waitUntil: "domcontentloaded" });
        await page.getByLabel("API Key").waitFor();
        await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
        if (enabled) await page.evaluate(() => window.fixtureToggle?.());
        await page.waitForFunction((expected) => document.querySelector('input[type="checkbox"]')?.checked === expected, enabled);
        assert.equal(await page.getByLabel("API Key").isDisabled(), enabled);
        await page.evaluate(() => document.getAnimations().forEach((animation) => animation.finish()));
        const box = await page.evaluate(() => {
          const rect = document.querySelector('[role="dialog"]').getBoundingClientRect();
          return { left: rect.left, right: rect.right, scrollWidth: document.documentElement.scrollWidth };
        });
        assert.ok(box.scrollWidth <= width, `page overflows at ${width}: ${box.scrollWidth}`);
        assert.ok(box.left >= 0 && box.right <= width, `dialog leaves the viewport at ${width}`);
        const file = path.join(output, `add-provider-env-key-${enabled ? "checked" : "unchecked"}-${width}-${theme}.png`);
        await page.screenshot({ path: file, fullPage: true });
        await page.close();
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(`PASS Add Provider env key screenshots: ${output}`);
} finally {
  await browser?.close();
  await vite.close();
}
