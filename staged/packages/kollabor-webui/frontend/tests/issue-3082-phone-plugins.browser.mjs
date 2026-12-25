// Component browser proof: node tests/issue-3082-phone-plugins.browser.mjs [output-folder]
// CHROME_PATH and PLAYWRIGHT_CORE_PATH select browser installations.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const vite = await createServer({
  root, configFile: false, plugins: [react(), tailwindcss()],
  resolve: { alias: [
    { find: "@/components/panels/FieldRenderer", replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
    { find: /^\.\/install$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
    { find: /^\.\/mount$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
    { find: /^\.\/loader$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
    { find: "@aliimam/icons", replacement: path.join(root, "node_modules/@aliimam/icons/dist/index.mjs") },
    { find: "@", replacement: path.join(root, "src") },
  ] },
  cacheDir: path.join(os.tmpdir(), `phone-plugins-proof-${process.pid}`),
  optimizeDeps: { entries: ["tests/issue-3082-phone-plugins.fixture.tsx"] },
  logLevel: "error", server: { host: "127.0.0.1", port: 0 },
});
let browser;
try {
  await vite.listen();
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH ?? "/usr/bin/chromium", args: ["--no-sandbox"] });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  page.on("pageerror", (error) => console.error(error));
  await page.goto(`http://127.0.0.1:${vite.httpServer.address().port}/tests/issue-3082-phone-plugins.fixture.html`, { waitUntil: "domcontentloaded", timeout: 120000 });
  const toggle = page.getByRole("switch", { name: "Deep Thought enabled" });
  await toggle.waitFor({ timeout: 120000 });
  assert.equal(await toggle.getAttribute("aria-checked"), "true");
  await toggle.click();
  await page.getByRole("dialog").getByRole("button", { name: "Turn Off" }).click();
  await page.waitForFunction(() => document.querySelector('[role="switch"]')?.getAttribute("aria-checked") === "false");
  await toggle.click();
  await page.waitForFunction(() => document.querySelector('[role="switch"]')?.getAttribute("aria-checked") === "true");
  assert.equal(new URL(page.url()).pathname, "/relay/v1/phone");
  if (process.argv[2]) {
    mkdirSync(process.argv[2], { recursive: true });
    await page.screenshot({ path: path.join(process.argv[2], "phone-plugins-390.png") });
  }
  console.log("Phone plugin switch turned off and on at 390px");
} finally {
  await browser?.close();
  await vite.close();
}
