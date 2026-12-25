// Browser proof for both neutral glyph cards in the Add Provider chooser.
// Run from the frontend: node tests/add-provider-glyphs-2723-browser-proof.mjs <output-folder>
// Omit the output folder to verify the chooser without writing screenshots.
// CHROME_PATH and PLAYWRIGHT_CORE_PATH select local browser installs; KOLLAB_BROWSER_ARTIFACT_DIR supplies the output folder.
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
  cacheDir: await mkdtemp(path.join(tmpdir(), "kollab-add-provider-glyphs-2723-vite-")),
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
const setTheme = (page, theme) => page.evaluate((mode) => {
  document.documentElement.classList.toggle("dark", mode === "dark");
}, theme);
const setFixtureState = (page) => page.evaluate(() => {
  if (typeof window.setProvidersProofState !== "function") {
    throw new Error("Providers proof fixture state controller is unavailable");
  }
  window.setProvidersProofState("populated");
});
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
  await page.screenshot({ path: path.join(path.resolve(outputDir), name), animations: "disabled" });
};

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
  const page = await browser.newPage({ viewport: { width: widths[0], height: 900 } });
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
  await page.goto(`${origin}/tests/providers-area-2330.fixture.html?state=populated`, { waitUntil: "commit" });
  await page.waitForFunction(() => typeof window.setProvidersProofState === "function", null, { timeout: 90_000 });

  const glyphCards = [
    { label: "Local ACP Command", icon: "SquareTerminal", suffix: "acp" },
    { label: "Custom Endpoint", icon: "Server", suffix: "custom" },
  ];
  const screenshots = [];
  for (const theme of themes) {
    for (const width of widths) {
      const height = width === 390 ? 844 : width === 820 ? 1000 : 900;
      await page.setViewportSize({ width, height });
      await setTheme(page, theme);
      await setFixtureState(page);
      await page.getByRole("button", { name: "Add Provider" }).waitFor({ state: "visible" });
      await page.getByRole("button", { name: "Add Provider" }).click();

      const dialog = page.getByRole("dialog", { name: "Add Provider" });
      await dialog.waitFor({ state: "visible" });
      assert.equal(await dialog.getAttribute("data-step"), "provider", "chooser should open on the provider step");
      const scrollViewport = dialog.locator("[data-dialog-scroll-viewport]");

      for (const cardInfo of glyphCards) {
        const card = dialog.getByRole("button", { name: new RegExp(cardInfo.label) });
        await scrollViewport.evaluate((element) => { element.scrollTop = 0; });
        await card.scrollIntoViewIfNeeded();
        await card.click();
        assert.equal(await card.getAttribute("aria-pressed"), "true", `${cardInfo.label} should be selectable`);
        const glyph = card.locator(`svg[data-icon="${cardInfo.icon}"]`);
        await glyph.waitFor({ state: "visible" });
        assert.equal(await glyph.count(), 1, `${cardInfo.label} should render one ${cardInfo.icon} glyph`);
        const className = await glyph.getAttribute("class") ?? "";
        assert.match(className, /(?:^|\s)size-4(?:\s|$)/, `${cardInfo.label} should use the brand-mark size`);
        assert.match(className, /(?:^|\s)text-muted-foreground(?:\s|$)/, `${cardInfo.label} should use the muted foreground`);

        const cardBounds = await card.boundingBox();
        const scrollBounds = await scrollViewport.boundingBox();
        assert.ok(cardBounds && scrollBounds, `${cardInfo.label} should have visible layout bounds`);
        assert.ok(cardBounds.x >= scrollBounds.x && cardBounds.x + cardBounds.width <= scrollBounds.x + scrollBounds.width + 1,
          `${cardInfo.label} should fit horizontally in the chooser at ${width}px`);
        assert.ok(cardBounds.y >= scrollBounds.y && cardBounds.y + cardBounds.height <= scrollBounds.y + scrollBounds.height + 1,
          `${cardInfo.label} should fit vertically in the chooser viewport at ${width}px`);
        await assertNoOverflow(page, `${cardInfo.label} at ${width}px`);

        const screenshot = `add-provider-glyphs-2723-${theme}-${width}-${cardInfo.suffix}.png`;
        await capture(page, screenshot);
        if (outputDir) screenshots.push(screenshot);
      }
    }
  }

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  const shotSummary = outputDir ? `; screenshots=${screenshots.join(", ")}` : "; screenshots not written";
  console.log(`PASS Add Provider glyph cards at 1440, 820, and 390px in dark and light themes${shotSummary}`);
} finally {
  await browser?.close();
  await vite.close();
  await rm(vite.config.cacheDir, { recursive: true, force: true });
}
