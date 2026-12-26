// Browser proof for the ownership guidance in both MCP settings surfaces.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = process.argv[2];
const messages = {
  agent: "MCP sign-in storage changed. Stop all Kollab processes on the agent computer. Keep the current files and restore the original sign-in storage if available.",
  app: "MCP sign-in storage changed. Stop all Kollab processes on the computer running Kollab. Keep the current files and restore the original sign-in storage if available.",
};
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), clearScreen: false,
  logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH,
    args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", async (route) => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  if (output) await mkdir(output, { recursive: true });
  for (const theme of ["dark", "light"]) for (const width of [390, 820, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    for (const surface of ["agent", "app"]) {
      const fixture = surface === "agent" ? "agent-settings-mcp-2129" : "mcp-settings-3467";
      await page.goto(`${origin}/tests/${fixture}.fixture.html?ownership=1`);
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      const dialog = page.getByRole("dialog");
      if (surface === "agent") {
        await dialog.getByRole("navigation", { name: "Settings areas" })
          .getByRole("button", { name: "MCP Servers" }).click();
        const pane = dialog.getByRole("tabpanel", { name: "MCP Servers" });
        await pane.getByText(messages.agent, { exact: true }).waitFor({ state: "visible" });
        await pane.getByRole("button", { name: "Connect", exact: true }).click();
        await pane.getByText(messages.agent, { exact: true }).waitFor({ state: "visible" });
      } else {
        await dialog.getByRole("button", { name: "MCP", exact: true }).click();
        const pane = dialog.getByRole("tabpanel", { name: "MCP" });
        await pane.getByText("documentation", { exact: true }).waitFor({ state: "visible" });
        await pane.getByRole("button", { name: "Edit", exact: true }).first().click();
        await pane.getByRole("button", { name: "Save Server", exact: true }).click();
        await pane.getByText(messages.app, { exact: true }).waitFor({ state: "visible" });
      }
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      const dimensions = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(dimensions.page <= dimensions.viewport + 1, `overflow ${surface} ${theme} ${width}`);
      if (output) await page.screenshot({ path: path.join(output, `${surface}-${theme}-${width}.png`),
        animations: "disabled", fullPage: true });
    }
  }
  assert.deepEqual(errors, []);
  console.log("Ownership guidance passed on both settings surfaces at 390, 820, and 1440px in both themes.");
} finally {
  await browser?.close();
  await vite.close();
}
