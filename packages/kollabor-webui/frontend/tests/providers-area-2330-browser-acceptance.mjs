// Browser proof for Providers, Profiles, and the Add Provider flow.
// Run from the frontend: node tests/providers-area-2330-browser-acceptance.mjs <output-folder>
// Use CHROME_PATH or PLAYWRIGHT_CORE_PATH for a local browser installation.
// Omit the output folder to assert the states without writing screenshots.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const outputDir = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
const widths = [1440, 820, 390];
const themes = ["dark", "light"];
const browserErrors = [];
const externalRequests = [];
const longProviderName = "Anthropic API — Regional Research Cluster With Extended Deployment Name";
const longProfileName = "Sonnet High — Primary Profile for Production and Batch Inference";
const longModelName = "claude-sonnet-5-5-regional-research-extended-context";
const vite = await createServer({
  root: frontendRoot,
  configFile: false,
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.join(frontendRoot, "src"),
      "@aliimam/icons": path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs"),
    },
  },
  cacheDir: await mkdtemp(path.join(tmpdir(), "kollab-providers-area-2330-vite-")),
  optimizeDeps: { entries: ["tests/providers-area-2330.fixture.tsx"] },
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
const capture = async (page, name) => {
  if (!outputDir) return;
  await waitForPaint(page);
  await page.screenshot({
    path: path.join(path.resolve(outputDir), name),
    animations: "disabled",
    fullPage: true,
  });
};
const assertNoOverflow = async (page, label) => {
  const bounds = await page.evaluate(() => ({
    documentWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
  }));
  assert.ok(bounds.documentWidth <= bounds.viewportWidth + 1, `horizontal overflow in ${label} at ${bounds.viewportWidth}px`);
};
const setTheme = (page, theme) => page.evaluate((mode) => {
  document.documentElement.classList.toggle("dark", mode === "dark");
}, theme);
const setFixtureState = (page, state) => page.evaluate((nextState) => {
  if (typeof window.setProvidersProofState !== "function") {
    throw new Error("Providers proof fixture state controller is unavailable");
  }
  window.setProvidersProofState(nextState);
}, state);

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
  const context = await browser.newContext({ viewport: { width: widths[0], height: 900 } });
  const page = await context.newPage();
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
  await page.goto(`${origin}/tests/providers-area-2330.fixture.html?state=populated`, {
    waitUntil: "commit",
  });
  await page.waitForFunction(
    () => typeof window.setProvidersProofState === "function",
    null,
    { timeout: 90_000 },
  );
  for (const theme of themes) {
    for (const width of widths) {
      const height = width === 390 ? 844 : width === 820 ? 1000 : 900;
      const suffix = `${theme}-${width}`;
      await page.setViewportSize({ width, height });
      await setFixtureState(page, "populated");
      await setTheme(page, theme);

      const profiles = page.getByRole("region", { name: "Profiles" });
      const visibleProfileNames = profiles.locator("p:visible");
      for (const name of ["Sonnet High", "GPT Balanced", "Local Medium"]) {
        await visibleProfileNames.filter({ hasText: name }).first().waitFor({ state: "visible" });
      }
      for (const state of [
        "Sonnet High Default Use",
        "GPT Balanced Default off",
        "Local Medium Default Fallback",
      ]) {
        const button = page.locator(`button[aria-label="${state}"]:visible`);
        await button.waitFor({ state: "visible" });
        assert.equal(await button.count(), 1, `${state} should appear once at ${width}px`);
      }
      await assertNoOverflow(page, "populated Providers and Profiles");
      await capture(page, `providers-area-2330-populated-${suffix}.png`);

      if (width <= 767) {
        await page.getByRole("button", { name: /Anthropic API/ }).first().click();
      }
      const details = page.getByRole("region", { name: "Anthropic API Provider Details" });
      await details.waitFor({ state: "visible" });
      assert.ok((await details.innerText()).includes("API Key"), "provider details should show the credential state");
      const modelSearch = details.getByRole("textbox", { name: "Search models" });
      const modelRows = details.locator("[data-model-row]");
      assert.ok(await modelRows.count() > 0, "provider details should show the model catalog");
      await modelSearch.fill("no matching model");
      assert.equal(await modelRows.count(), 0, "catalog search should filter model rows");
      await modelSearch.fill("claude");
      assert.equal(await modelRows.count(), 1, "catalog search should restore matching models");
      assert.equal(await details.getByRole("button", { name: "Refresh Catalog" }).count(), 1);
      await assertNoOverflow(page, "provider details and catalog");
      if ((width === 1440 && theme === "dark") || (width === 390 && theme === "light")) {
        await capture(page, `providers-area-2330-details-${suffix}.png`);
      }
      if (width <= 767) await page.getByRole("button", { name: "‹ Providers" }).click();

      await page.getByRole("button", { name: "Add Provider" }).click();
      const dialog = page.getByRole("dialog", { name: "Add Provider" });
      await dialog.waitFor({ state: "visible" });
      assert.equal(await dialog.getAttribute("data-step"), "provider");
      await dialog.getByRole("button", { name: /Local ACP Command/ }).click();
      if ((width === 1440 && theme === "dark") || (width === 390 && theme === "light")) {
        await capture(page, `providers-area-2330-add-provider-provider-${suffix}.png`);
      }

      await dialog.getByRole("button", { name: "Next" }).click();
      assert.equal(await dialog.getAttribute("data-step"), "name");
      await dialog.getByRole("textbox", { name: "Name" }).fill("Browser Proof Harness");
      if ((width === 1440 && theme === "dark") || (width === 390 && theme === "light")) {
        await capture(page, `providers-area-2330-add-provider-name-${suffix}.png`);
      }

      await dialog.getByRole("button", { name: "Next" }).click();
      assert.equal(await dialog.getAttribute("data-step"), "connect");
      await dialog.getByRole("textbox", { name: "Command" }).waitFor({ state: "visible" });
      await dialog.getByText("Environment Variables").waitFor({ state: "visible" });
      await assertNoOverflow(page, "Add Provider connect step");
      if ((width === 1440 && theme === "dark") || (width === 390 && theme === "light")) {
        await capture(page, `providers-area-2330-add-provider-connect-${suffix}.png`);
      }

      await setFixtureState(page, "empty");
      await page.getByRole("heading", { name: "No Providers Yet" }).waitFor({ state: "visible" });
      assert.equal(await page.getByRole("region", { name: "Profiles" }).count(), 0);
      await assertNoOverflow(page, "empty Providers state");
      await capture(page, `providers-area-2330-empty-${suffix}.png`);
      if ((width === 1440 && theme === "dark") || (width === 390 && theme === "light")) {
        await page.getByRole("button", { name: "Add Provider" }).click();
        const emptyDialog = page.getByRole("dialog", { name: "Add Provider" });
        await emptyDialog.waitFor({ state: "visible" });
        assert.equal(await emptyDialog.getAttribute("data-step"), "provider");
      }
      if (width === 1440 && theme === "dark") {
        await setFixtureState(page, "chatgpt");
        await page.getByRole("button", { name: "ChatGPT", exact: true }).waitFor({ state: "visible" });
        await page.getByRole("button", { name: "Add Provider" }).click();
        const chatgptDialog = page.getByRole("dialog", { name: "Add Provider" });
        await chatgptDialog.getByRole("button", { name: /ChatGPT/ }).click();
        await chatgptDialog.getByRole("button", { name: "Next" }).click();
        assert.equal(await chatgptDialog.getAttribute("data-step"), "connect");
        assert.equal(await chatgptDialog.getByRole("textbox", { name: "Name" }).count(), 0);
        await chatgptDialog.getByText("Sign in with the ChatGPT account").waitFor({ state: "visible" });
        await capture(page, "issue-2653-chatgpt-provider-label.png");
      }
    }
  }

  for (const { theme, width, height } of [
    { theme: "dark", width: 1440, height: 900 },
    { theme: "light", width: 390, height: 844 },
  ]) {
    await page.setViewportSize({ width, height });
    await setFixtureState(page, "long");
    await setTheme(page, theme);
    const profiles = page.getByRole("region", { name: "Profiles" });
    await profiles.locator("p:visible").filter({ hasText: longProfileName }).first().waitFor({ state: "visible" });
    if (width <= 767) {
      await page.getByRole("button", { name: new RegExp(longProviderName) }).first().click();
    }
    const details = page.getByRole("region", { name: `${longProviderName} Provider Details` });
    await details.waitFor({ state: "visible" });
    await details.getByText(longModelName, { exact: true }).first().waitFor({ state: "visible" });
    await assertNoOverflow(page, "long Provider and Profile text");
    await capture(page, `providers-area-2330-long-${theme}-${width}.png`);
  }

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  console.log("Providers, Profiles, catalog search, and all Add Provider steps passed at 1440, 820, and 390px in dark and light themes.");
} finally {
  await browser?.close();
  await vite.close();
  await rm(vite.config.cacheDir, { recursive: true, force: true });
}
