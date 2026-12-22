// Run: node tests/panel-success-3057-browser-proof.mjs <output-folder>
// Set CHROME_PATH to select a browser. Saves light and dark screenshots at 390, 820 and 1280px.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? "dist/ui-proof");
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: ["--no-sandbox"] });
  await mkdir(output, { recursive: true });
  for (const theme of ["light", "dark"]) {
    for (const width of [390, 820, 1280]) {
      const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 900 } });
      await page.goto(`${origin}/tests/acceptance/panel-success-3057.html`);
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      if (width === 390) await page.getByRole("navigation", { name: "Settings areas" }).getByRole("button", { name: "Network" }).click();
      await page.getByRole("tab", { name: "Access" }).click();
      await page.getByRole("button", { name: "Accept" }).click();
      const notice = page.getByRole("status").filter({ hasText: "Device can now message" });
      await notice.waitFor();
      assert.match(await notice.getAttribute("class"), /text-highlight/);
      const colors = await notice.evaluate((element) => ({ actual: getComputedStyle(element).color, token: getComputedStyle(document.documentElement).getPropertyValue("--highlight").trim() }));
      assert.ok(colors.actual && colors.token);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.screenshot({ path: path.join(output, `panel-success-3057-${theme}-${width}.png`), animations: "disabled", fullPage: true });
      await page.close();
    }
  }
  console.log("PASS: panel success notice at 390, 820 and 1280px in light and dark themes");
} finally {
  await browser?.close();
  await vite.close();
}
