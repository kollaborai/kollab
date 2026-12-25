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
    await page.goto(`${origin}/tests/issue-3467-cimd-settings.fixture.html`);
    await page.evaluate((value) => document.documentElement.classList.toggle("dark", value === "dark"), theme);
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "MCP", exact: true }).click();
    const pane = dialog.getByRole("tabpanel", { name: "MCP" });
    await pane.getByRole("button", { name: "Add Server" }).click();
    await pane.getByLabel("Server Name").fill("fixture");
    await pane.getByLabel("Server URL").fill("https://resource.example/mcp");
    await pane.getByText("Advanced sign-in", { exact: true }).click();
    const metadata = pane.getByLabel("Client metadata URL (optional)");
    await metadata.fill("https://client.example/client.json?version=public");
    await pane.getByText("This public address is sent to the sign-in provider.", { exact: false }).waitFor();
    const bounds = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: innerWidth }));
    assert.ok(bounds.document <= bounds.viewport + 1, `overflow ${theme} ${width}`);
    await page.evaluate(async () => { await document.fonts.ready; await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))); });
    if (output) await page.screenshot({ path: path.join(output, `cimd-settings-${theme}-${width}.png`), animations: "disabled", fullPage: true });
    await pane.getByRole("button", { name: "Save Server" }).click();
    await pane.getByText("fixture", { exact: true }).waitFor();
    await pane.getByRole("button", { name: "Edit" }).click();
    await pane.getByText("Advanced sign-in", { exact: true }).click();
    assert.equal(await pane.getByLabel("Client metadata URL (optional)").inputValue(), "https://client.example/client.json?version=public");
  }
  assert.deepEqual(errors, []);
  console.log("MCP metadata settings fixture passed at 390, 820, and 1440px in both themes.");
} finally { await browser?.close(); await vite.close(); }
