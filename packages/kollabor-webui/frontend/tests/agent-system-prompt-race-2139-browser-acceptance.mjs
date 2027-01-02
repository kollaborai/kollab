// Browser proof for the System Prompt tab while an old agent definition resolves late.
// Run from the frontend: node tests/agent-system-prompt-race-2139-browser-acceptance.mjs <output-folder>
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
const widths = [390, 820, 1280];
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

  if (outputDir) await mkdir(path.resolve(outputDir), { recursive: true });
  for (const theme of themes) {
    for (const width of widths) {
      const height = width === 390 ? 844 : width === 820 ? 1000 : 900;
      const page = await browser.newPage({ viewport: { width, height } });
      page.on("pageerror", (error) => browserErrors.push(error.message));
      page.on("console", (message) => {
        if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) browserErrors.push(message.text());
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

      await page.goto(`${origin}/tests/agent-system-prompt-race-2139.fixture.html`, {
        waitUntil: "domcontentloaded",
      });
      await page.evaluate((mode) => {
        document.documentElement.classList.toggle("dark", mode === "dark");
      }, theme);

      const dialog = page.getByRole("dialog");
      await dialog.waitFor({ state: "visible" });
      const nav = dialog.getByRole("navigation", { name: "Settings areas" });
      const systemPromptTab = nav.getByRole("button", { name: "System Prompt" });
      assert.equal(await systemPromptTab.getAttribute("aria-current"), "page");
      await systemPromptTab.click();
      await page.waitForFunction(() => window.__systemPromptRace?.requestedAgents.includes("alpha"));

      await page.evaluate(() => window.__systemPromptRace.switchActiveAgentToBeta());
      await page.waitForFunction(() => window.__systemPromptRace?.requestedAgents.includes("beta"));
      const rolePrompt = dialog.getByRole("textbox", { name: "Role Prompt" });
      await rolePrompt.waitFor({ state: "visible" });
      await dialog.getByText("Prompt Sections", { exact: true }).waitFor({ state: "visible" });
      await dialog.getByText("beta shared guidance", { exact: true }).waitFor({ state: "visible" });
      assert.equal(await rolePrompt.inputValue(), "Role prompt for beta");

      await page.evaluate(() => new Promise((resolve) => {
        window.__systemPromptRace.resolveAlphaDefinition();
        queueMicrotask(() => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      }));
      assert.equal(await rolePrompt.inputValue(), "Role prompt for beta", "late alpha response must not replace beta's prompt");
      await dialog.getByText("beta shared guidance", { exact: true }).waitFor({ state: "visible" });
      assert.equal(await dialog.getByText("alpha shared guidance", { exact: true }).count(), 0);
      if (width === 1280) assert.equal(await nav.getByRole("button", { name: "Agent Type" }).count(), 1);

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
          path: path.join(path.resolve(outputDir), `agent-system-prompt-race-2139-${theme}-${width}.png`),
          animations: "disabled",
          fullPage: true,
        });
      }
      await page.close();
    }
  }

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  console.log("Agent Settings System Prompt active-agent race browser proof passed for dark and light themes at 390, 820, and 1280px.");
} finally {
  await browser?.close();
  await vite.close();
}
