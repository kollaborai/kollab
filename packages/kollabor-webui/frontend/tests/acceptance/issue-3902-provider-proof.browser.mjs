import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "../..");
const screenshotDir = process.argv[2] ?? "/tmp/kollab-3902-provider-proof";
const executablePath = process.env.CHROME_PATH ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
});
let browser;
const browserErrors = [];
const externalRequests = [];

try {
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  browser = await chromium.launch({ headless: true, executablePath });
  await mkdir(screenshotDir, { recursive: true });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) {
      browserErrors.push(message.text());
    }
  });
  const origin = `http://127.0.0.1:${address.port}`;
  await page.route("**/*", async (route) => {
    const requested = new URL(route.request().url());
    if (requested.origin !== origin) {
      externalRequests.push(requested.href);
      await route.abort();
      return;
    }
    await route.continue();
  });

  await page.goto(`${origin}/tests/acceptance/issue-3902-provider-proof.html`, {
    waitUntil: "domcontentloaded",
    timeout: 120_000,
  });
  for (const width of [390, 820, 1440]) {
    for (const theme of ["light", "dark"]) {
      await page.setViewportSize({ width, height: 844 });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      if (width < 768 && theme === "light") {
        await page.getByRole("button", { name: "Disposable Browser Harness", exact: true }).click();
      }
      try {
        await page.getByRole("heading", { name: "Disposable Browser Harness", exact: true }).waitFor();
      } catch (error) {
        console.error("Fixture body:", await page.locator("body").innerText());
        console.error("Browser errors:", browserErrors);
        throw error;
      }
      await page.screenshot({ path: path.join(screenshotDir, `provider-${width}-${theme}.png`), fullPage: true, animations: "disabled" });

      if (width === 390 && theme === "dark") {
        await page.getByRole("button", { name: "Edit", exact: true }).click();
        const connect = page.locator('[data-step="connect"]');
        await connect.waitFor();
        assert.match(await connect.innerText(), /Safe OpenCode Adapter/);
        assert.equal(await connect.getByLabel("Command").count(), 0, "saved command must remain hidden");
        assert.equal(await connect.getByRole("button", { name: "Replace Command and Arguments" }).count(), 1);
        assert.equal((await connect.innerText()).includes("••••••••"), false, "sentinel must not render as executable text");
        const dialogBox = await connect.boundingBox();
        assert.ok(dialogBox && dialogBox.x >= 0 && dialogBox.x + dialogBox.width <= width + 1,
          "edit dialog must fit the narrow viewport");
        await page.screenshot({ path: path.join(screenshotDir, "edit-connect-390-dark.png"), fullPage: true, animations: "disabled" });

        await page.getByRole("button", { name: "Back", exact: true }).click();
        await page.locator('[data-step="name"]').waitFor();
        await page.getByRole("button", { name: "Back", exact: true }).click();
        await page.locator('[data-step="provider"]').waitFor();
        await page.getByRole("button", { name: "Cancel", exact: true }).click();
        await connect.waitFor({ state: "hidden" });
        assert.equal(await page.evaluate(() => window.providerProofUpdates.length), 0,
          "Back/Cancel must not save provider settings");

        await page.getByRole("button", { name: "Edit", exact: true }).click();
        await page.locator('[data-step="connect"]').waitFor();
        await page.getByRole("button", { name: "Cancel", exact: true }).click();
        await page.locator('[data-step="connect"]').waitFor({ state: "hidden" });

        const check = page.getByRole("button", { name: "Phone Check Connection" });
        await check.click();
        await page.waitForFunction(() =>
          document.querySelector('button[aria-label="Phone Check Connection"]')?.textContent?.trim() === "Checking…",
        );
        assert.equal(await check.isDisabled(), true, "pending check action must be disabled");
        assert.equal(await page.evaluate(() => window.providerProofCalls), 1,
          "one synthetic provider check should be in flight");
        await page.evaluate(() => window.resolveProviderProofCheck?.({
          success: true,
          message: "Disposable fixture connection passed.",
        }));
        await page.getByText("Disposable fixture connection passed.", { exact: true }).waitFor();
        await page.waitForFunction(() => window.providerProofCatalogStarted);
        assert.equal(await page.evaluate(() => window.providerProofCatalogFinished), false,
          "feedback must appear before catalog refresh finishes");
        await page.screenshot({ path: path.join(screenshotDir, "check-result-390-dark.png"), fullPage: true, animations: "disabled" });
        await page.evaluate(() => window.resolveProviderProofCatalog?.());
        await page.waitForFunction(() => window.providerProofCatalogFinished);
      }
    }
  }

  assert.deepEqual(browserErrors, [], "browser reported a page or console error");
  console.log(`PASS fake-provider browser proof at 390/820/1440px in light/dark; screenshots: ${screenshotDir}`);
  console.log(`Blocked external requests: ${externalRequests.length}; fake API only; no live provider settings.`);
} finally {
  await browser?.close();
  await vite.close();
}
