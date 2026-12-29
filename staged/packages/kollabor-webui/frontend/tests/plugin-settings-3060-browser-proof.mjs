// Browser proof for Settings > Plugins: empty Installed and the selected built-in description/surface.
// Run from the frontend folder: node tests/plugin-settings-3060-browser-proof.mjs [output-folder]
// Omit the output folder to verify the states without saving screenshots.
// CHROME_PATH and PLAYWRIGHT_CORE_PATH select local browser installs.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { existsSync, mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const fixturePath = path.join(here, "plugin-settings-3060.fixture.html");
const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const widths = [1440, 820, 390];
const themes = ["dark", "light"];
const browserErrors = [];

assert.ok(existsSync(fixturePath), "Settings > Plugins proof fixture must stage the empty Installed and selected built-in states");

const vite = await createServer({
  root: frontendRoot,
  configFile: false,
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: [
      { find: "@/components/panels/FieldRenderer", replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
      { find: /^\.\/install$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
      { find: /^\.\/mount$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
      { find: /^\.\/loader$/, replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
      { find: "@/utils/page-route", replacement: path.join(here, "plugin-settings-3060-stubs.tsx") },
      { find: "@aliimam/icons", replacement: path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs") },
      { find: "@", replacement: path.join(frontendRoot, "src") },
    ],
  },
  cacheDir: path.join(os.tmpdir(), `kollab-plugin-settings-3060-vite-${process.pid}`),
  optimizeDeps: { entries: ["tests/plugin-settings-3060.fixture.tsx"] },
  base: "./",
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;

const waitForPaint = async (page) => page.evaluate(async () => {
  await document.fonts.ready;
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
});
const setTheme = (page, theme) => page.evaluate((mode) => {
  document.documentElement.classList.toggle("dark", mode === "dark");
}, theme);
const setState = (page, state) => page.evaluate(async (next) => {
  if (typeof window.setPluginSettingsProofState !== "function") {
    throw new Error("Settings > Plugins proof fixture state controller is unavailable");
  }
  await window.setPluginSettingsProofState(next);
}, state);
const assertNoOverflow = async (page, label) => {
  const bounds = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  assert.ok(bounds.documentWidth <= bounds.viewportWidth + 1, `horizontal overflow in ${label}: ${bounds.documentWidth}px`);
};
const capture = async (page, name) => {
  if (!outputDir) return;
  await waitForPaint(page);
  await page.screenshot({ path: path.join(outputDir, name), animations: "disabled" });
};
const assertEmptyInstalled = async (page) => {
  await page.getByText("No plugins yet.", { exact: true }).waitFor({ state: "visible" });
  const emptyContainers = await page.locator("nav section div").evaluateAll((nodes) => nodes.filter(
    (node) => node.children.length === 0 && node.className.includes("bg-foreground/[0.035]"),
  ).length);
  assert.equal(emptyContainers, 0, "empty Installed group must not render a shaded list container");
};
const assertSelectedBuiltIn = async (page) => {
  const row = page.getByRole("button", { name: "Deep Thought", exact: true });
  await row.waitFor({ state: "visible" });
  await row.click();
  assert.equal(await row.getAttribute("aria-pressed"), "true", "Deep Thought must be the selected plugin");
  const detail = page.locator('section[aria-label="Deep Thought details"]');
  await detail.waitFor({ state: "visible" });
  const text = await detail.innerText();
  assert.match(text, /Asks several reasoning passes in parallel before the main model answers\./);
  assert.match(text, /Works In: Terminal and web UI/);
};

try {
  if (outputDir) mkdirSync(outputDir, { recursive: true });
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
  page.on("requestfailed", (request) => browserErrors.push(`${request.url()}: ${request.failure()?.errorText ?? "request failed"}`));
  page.on("response", (response) => {
    if (!response.ok()) browserErrors.push(`HTTP ${response.status()} ${response.url()}`);
  });
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) browserErrors.push(message.text());
  });
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).origin !== origin) {
      await route.abort();
      return;
    }
    await route.continue();
  });
  const response = await page.goto(`${origin}/tests/plugin-settings-3060.fixture.html`, { waitUntil: "commit" });
  assert.equal(response?.status(), 200, "Settings > Plugins proof fixture must load");
  await page.waitForFunction(() => typeof window.setPluginSettingsProofState === "function", null, { timeout: 90_000 });

  for (const theme of themes) {
    for (const width of widths) {
      const height = width === 390 ? 844 : 900;
      await page.setViewportSize({ width, height });
      await setTheme(page, theme);

      await setState(page, "empty");
      await assertEmptyInstalled(page);
      await assertNoOverflow(page, `empty Installed, ${theme}, ${width}px`);
      await capture(page, `plugin-settings-empty-installed-${theme}-${width}.png`);

      await setState(page, "selected");
      await assertEmptyInstalled(page);
      await assertSelectedBuiltIn(page);
      await assertNoOverflow(page, `selected built-in, ${theme}, ${width}px`);
      await capture(page, `plugin-settings-selected-deep-thought-${theme}-${width}.png`);
    }
  }

  assert.deepEqual(browserErrors, [], `browser errors: ${browserErrors.join(" | ")}`);
  console.log(`PASS: empty Installed and selected Deep Thought at ${widths.join(", ")}px in ${themes.join(" and ")} themes`);
} finally {
  await browser?.close();
  await vite.close();
}
