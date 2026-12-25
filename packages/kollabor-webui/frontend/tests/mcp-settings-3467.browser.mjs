import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), clearScreen: false, logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH, args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", async (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  if (output) await mkdir(output, { recursive: true });
  for (const theme of ["dark", "light"]) for (const width of [390, 820, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.goto(`${origin}/tests/mcp-settings-3467.fixture.html`);
    await page.evaluate((value) => document.documentElement.classList.toggle("dark", value === "dark"), theme);
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "MCP", exact: true }).click();
    const pane = dialog.getByRole("tabpanel", { name: "MCP" });
    await pane.getByText("documentation", { exact: true }).waitFor();
    await pane.getByRole("button", { name: "Add Server" }).click();
    await pane.getByText("Server URL", { exact: true }).waitFor();
    const bounds = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: innerWidth }));
    assert.ok(bounds.document <= bounds.viewport + 1, `overflow ${theme} ${width}`);
    await page.evaluate(async () => { await document.fonts.ready; await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))); });
    if (output) await page.screenshot({ path: path.join(output, `app-mcp-${theme}-${width}.png`), animations: "disabled", fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log("App Settings MCP browser proof passed at 390, 820, and 1440px in both themes.");
} finally { await browser?.close(); await vite.close(); }
