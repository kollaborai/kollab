// Browser proof for the real Agent Settings MCP Servers tab with synthetic rows.
// Run from the frontend: node tests/agent-settings-mcp-2129-browser-acceptance.mjs <output-folder>
// Set CHROME_PATH or PLAYWRIGHT_CORE_PATH to use a locally installed browser.
// Omit the output folder to run assertions without writing screenshots.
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
const widths = [390, 820, 1440];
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
  const page = await browser.newPage({ viewport: { width: widths[0], height: 844 } });
  await page.addInitScript(() => { window.open = () => null; });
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
      await page.goto(`${origin}/tests/agent-settings-mcp-2129.fixture.html`, {
        waitUntil: "domcontentloaded",
      });
      await page.evaluate((mode) => {
        document.documentElement.classList.toggle("dark", mode === "dark");
      }, theme);

      const dialog = page.getByRole("dialog");
      await dialog.waitFor({ state: "visible" });
      const nav = dialog.getByRole("navigation", { name: "Settings areas" });
      const mcpTab = nav.getByRole("button", { name: "MCP Servers" });
      assert.equal(await mcpTab.getAttribute("aria-current"), "page");
      await mcpTab.click();

      const pane = dialog.getByRole("tabpanel", { name: "MCP Servers" });
      await pane.getByText("workspace-files", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("Connected · 3 Tools", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("local-index", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("Not Connected", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("Kollab could not access local connection storage. Check permissions and try again.", { exact: true }).waitFor({ state: "visible" });
      await pane.getByRole("button", { name: "Manage Servers" }).waitFor({ state: "visible" });
      assert.equal(await pane.getByRole("button", { name: "Connect", exact: true }).count(), 1);
      assert.equal(await pane.getByRole("button", { name: "Disconnect", exact: true }).count(), 1);
      const visibleText = await pane.innerText();
      assert.ok(!visibleText.includes("read_file"), "tool names must not appear in the MCP list");
      assert.ok(!visibleText.includes("fixture process details"), "server errors must not appear in the MCP list");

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
          path: path.join(path.resolve(outputDir), `agent-settings-mcp-2129-${theme}-${width}.png`),
          animations: "disabled",
          fullPage: true,
        });
      }
      await pane.getByRole("button", { name: "Connect", exact: true }).click();
      await pane.getByText("Waiting for sign-in to local-index.", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("Requested access: read.", { exact: true }).waitFor({ state: "visible" });
      assert.equal(await pane.getByText("Kollab could not access local connection storage. Check permissions and try again.", { exact: true }).count(), 0);
      await page.waitForFunction(() => window.__remoteMcpPolls > 0);
      if (outputDir) {
        await page.screenshot({
          path: path.join(path.resolve(outputDir), `agent-settings-mcp-remote-${theme}-${width}.png`),
          animations: "disabled",
          fullPage: true,
        });
      }
      await pane.getByRole("button", { name: "Cancel", exact: true }).click();
      await pane.getByText("Sign-in was cancelled.", { exact: true }).waitFor({ state: "visible" });
      assert.equal(await page.evaluate(() => window.__remoteMcpCancels), 1);
      await page.evaluate(() => { window.__callbackMismatch = true; });
      await pane.getByRole("button", { name: "Connect", exact: true }).click();
      await pane.getByText("The agent could not confirm its sign-in address. Restart the agent and try again.", { exact: true }).waitFor({ state: "visible" });
      assert.equal(await pane.getByText("Kollab could not access local connection storage. Check permissions and try again.", { exact: true }).count(), 0);
      const dimensions = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(dimensions.page <= dimensions.viewport + 1, `callback guidance overflows at ${theme} ${width}`);
      if (outputDir) {
        await page.screenshot({
          path: path.join(path.resolve(outputDir), `agent-settings-mcp-callback-${theme}-${width}.png`),
          animations: "disabled", fullPage: true,
        });
      }
      await pane.getByRole("button", { name: "Disconnect", exact: true }).click();
      await pane.getByText("Stop Failed", { exact: true }).waitFor({ state: "visible" });
      await pane.getByText("The server did not stop. Retry disconnecting.", { exact: true }).waitFor({ state: "visible" });
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      assert.ok((await page.evaluate(() => document.documentElement.scrollWidth)) <= width + 1);
      if (outputDir) {
        await page.screenshot({
          path: path.join(path.resolve(outputDir), `agent-settings-mcp-stop-failed-${theme}-${width}.png`),
          animations: "disabled", fullPage: true,
        });
      }
      await pane.getByRole("button", { name: "Retry Disconnect", exact: true }).click();
      await pane.getByText("Stop Failed", { exact: true }).waitFor({ state: "hidden" });
    }
  }

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  console.log("Agent Settings MCP Servers browser proof passed for dark and light themes at 390, 820, and 1440px.");
} finally {
  await browser?.close();
  await vite.close();
}
