// Run from the frontend after npm run build: node tests/issue-3777.browser-proof.mjs <output-folder>
// CHROME_PATH and PLAYWRIGHT_CORE_PATH select local browser installations.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { ownViteServer } from "./vite-bundled.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] || "shots");
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const vite = await ownViteServer({ root, configFile: false, plugins: [react(), tailwindcss()], resolve: { alias: { "@": path.join(root, "src"), "@aliimam/icons": path.join(root, "node_modules/@aliimam/icons/dist/index.mjs") } }, optimizeDeps: { entries: ["tests/issue-3777.fixture.tsx"] }, logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await mkdir(output, { recursive: true });
  await vite.listen();
  const address = vite.httpServer.address();
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  for (const width of [1440, 820, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.goto(`http://127.0.0.1:${address.port}/tests/issue-3777.fixture.html`, { waitUntil: "commit" });
    await page.waitForFunction(() => typeof window.failInstall === "function", null, { timeout: 90_000 });
    const provider = page.getByRole("button", { name: /Claude Code/ }).first();
    await provider.waitFor({ state: "visible", timeout: 90_000 });
    await provider.click();
    const checkConnection = page.getByRole("button", { name: /Check Connection/ }).first();
    await checkConnection.waitFor({ state: "visible" });
    await checkConnection.click();
    await page.getByRole("button", { name: "Install", exact: true }).click();
    await page.getByRole("button", { name: "Installing…" }).waitFor();
    await page.screenshot({ path: path.join(output, `issue-3777-installing-${width}.png`), fullPage: true });
    await page.evaluate(() => window.failInstall());
    await page.getByRole("alert").filter({ hasText: "No internet connection" }).waitFor();
    assert.equal(await page.locator('a[href="https://nodejs.org"]').count(), 0);
    await page.screenshot({ path: path.join(output, `issue-3777-failure-${width}.png`), fullPage: true });
    await page.close();
  }
  console.log("Adapter install progress and failure passed at 1440, 820, and 390px.");
} finally { await browser?.close(); await vite.close(); }
