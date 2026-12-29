// Browser acceptance proof for the first Profile when the seeded local provider exists.
// Run from the frontend: node tests/first-profile-seeded-provider-3352.browser.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { createServer } from "vite";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const vite = await createServer({ root, configFile: false, plugins: [react(), tailwindcss()], resolve: { alias: { "@": path.join(root, "src"), "@aliimam/icons": path.join(root, "node_modules/@aliimam/icons/dist/index.mjs") } }, logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  const page = await browser.newPage({ viewport: { width: 820, height: 1000 } });
  await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/first-profile-seeded-provider-3352.html`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Custom Endpoint" }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Name").fill("My Server");
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Base URL").fill("http://127.0.0.1:9000/v1");
  await page.getByRole("button", { name: "Check Connection" }).click();
  await page.getByRole("button", { name: "Add Provider" }).click();
  await page.waitForFunction(() => window.firstProfileProof.created.length === 1, null, { timeout: 10000 });
  const calls = await page.evaluate(() => window.firstProfileProof);
  assert.deepEqual(calls.created, [{ name: "qwen3-32b", provider_profile: "My Server", model: "qwen3-32b" }]);
  assert.deepEqual(calls.jobs, [{ default: { use: "qwen3-32b" } }]);
  console.log("PASS seeded provider first-Profile browser acceptance");
} finally {
  await browser?.close();
  await vite.close();
}
