// Browser proof for the Providers area with three synthetic Profiles and Default job states.
// Run from the frontend: node tests/providers-area-2330-browser-acceptance.mjs <output-folder>
// Use CHROME_PATH or PLAYWRIGHT_CORE_PATH for a local browser installation.
// Omit the output folder to assert the layout without writing screenshots.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const outputDir = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
const widths = [1440, 820, 390];
const themes = ["dark", "light"];
const browserErrors = [];
const externalRequests = [];
const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;

try {
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const page = await browser.newPage({ viewport: { width: widths[0], height: 900 } });
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") browserErrors.push(message.text());
  });
  await page.route("**/*", async (route) => {
    const requested = new URL(route.request().url());
    if (requested.origin !== origin) {
      externalRequests.push(requested.href);
      await route.abort();
      return;
    }
    await route.continue();
  });

  if (outputDir) await mkdir(path.resolve(outputDir), { recursive: true });
  for (const theme of themes) {
    for (const width of widths) {
      const height = width === 390 ? 844 : width === 820 ? 1000 : 900;
      await page.setViewportSize({ width, height });
      await page.goto(`${origin}/tests/providers-area-2330.fixture.html`, {
        waitUntil: "domcontentloaded",
      });
      await page.evaluate((mode) => {
        document.documentElement.classList.toggle("dark", mode === "dark");
      }, theme);

      const profiles = page.getByRole("region", { name: "Profiles" });
      await profiles.getByText("Sonnet High", { exact: true }).waitFor({ state: "visible" });
      await profiles.getByText("GPT Balanced", { exact: true }).waitFor({ state: "visible" });
      await profiles.getByText("Local Medium", { exact: true }).waitFor({ state: "visible" });
      for (const state of [
        "Sonnet High Default Use",
        "GPT Balanced Default off",
        "Local Medium Default Fallback",
      ]) {
        const button = page.locator(`button[aria-label="${state}"]:visible`);
        await button.waitFor({ state: "visible" });
        assert.equal(await button.count(), 1, `${state} should appear once at ${width}px`);
      }

      const bounds = await page.evaluate(() => ({
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: window.innerWidth,
      }));
      assert.ok(bounds.documentWidth <= bounds.viewportWidth + 1, `horizontal overflow at ${width}px`);
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      if (outputDir) {
        await page.screenshot({
          path: path.join(path.resolve(outputDir), `providers-area-2330-${theme}-${width}.png`),
          animations: "disabled",
          fullPage: true,
        });
      }
    }
  }

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  console.log("Providers area browser proof passed for Use, Fallback, and off at 1440, 820, and 390px in dark and light themes.");
} finally {
  await browser?.close();
  await vite.close();
}
