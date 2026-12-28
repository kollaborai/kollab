// Model switches (#2343), in a real browser: in Add Provider you switch found models off and
// they save as hidden; in a Provider's details a hidden model shows switched off and turning it
// on saves at once; the default model's switch stays on. Nothing overflows at 390, 820 and
// 1280px in both themes. Fake API, no engine.
// Run: node tests/model-visibility-2343.browser.mjs (CHROME_PATH picks the browser;
// MODEL_VISIBILITY_SHOTS=<dir> writes screenshots).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.env.MODEL_VISIBILITY_SHOTS;
const errors = [];

const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;
const fits = (page, width, scope) => page.evaluate((selector) => {
  const box = (document.querySelector(selector) ?? document.body).getBoundingClientRect();
  const inside = [...document.querySelectorAll(`${selector} button, ${selector} input`)].every((el) => {
    const r = el.getBoundingClientRect();
    return r.width === 0 || (r.left >= box.left - 0.5 && r.right <= box.right + 0.5);
  });
  return { inside, documentWidth: document.documentElement.scrollWidth };
}, scope).then((seen) => {
  assert.ok(seen.documentWidth <= width, `page overflows at ${width}px (${seen.documentWidth})`);
  assert.ok(seen.inside, `a control leaves ${scope} at ${width}px`);
});
const state = (page, model) => page.getByRole("switch", { name: `Show ${model}` }).getAttribute("aria-checked");

try {
  await vite.listen();
  const origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultTimeout(120_000); // vite's first compile of the page is slow on a loaded host
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) errors.push(`${message.text()} ${message.location()?.url ?? ""}`); });
  if (shots) await mkdir(shots, { recursive: true });

  for (const theme of ["dark", "light"]) {
    for (const width of [390, 820, 1280]) {
      const where = `${theme} ${width}px`;
      await page.setViewportSize({ width, height: 900 });

      await page.goto(`${origin}/tests/acceptance/model-visibility-2343.html`, { waitUntil: "domcontentloaded" });
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await page.getByRole("button", { name: /^Custom Endpoint/ }).click();
      await page.getByRole("button", { name: "Next" }).click();
      await page.getByLabel("Name").fill("Local Models");
      await page.getByRole("button", { name: "Next" }).click();
      await page.getByLabel("Base URL").fill("http://localhost:1234/v1");
      await page.getByRole("button", { name: "Check Connection" }).click();
      await page.getByText("Connected · 5 models found").waitFor();
      assert.equal(await page.getByRole("switch", { name: "Show qwen3-32b" }).isDisabled(), true, where);
      await page.getByRole("switch", { name: "Show llama-4-scout" }).click();
      await page.getByRole("switch", { name: "Show nomic-embed-text" }).click();
      assert.equal(await state(page, "llama-4-scout"), "false", where);
      assert.equal(await state(page, "qwen3-coder-30b"), "true", where);
      await fits(page, width, '[role="dialog"]');
      if (shots) await page.screenshot({ path: path.join(shots, `add-provider-${theme}-${width}.png`) });
      await page.getByRole("button", { name: "Add Provider" }).click();
      await page.waitForFunction(() => Boolean(window.created));
      assert.deepEqual(await page.evaluate(() => window.created.hidden_models), ["llama-4-scout", "nomic-embed-text"], where);

      await page.goto(`${origin}/tests/acceptance/model-visibility-2343.html?view=providers`, { waitUntil: "domcontentloaded" });
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await page.getByRole("button", { name: "Local Models" }).first().click();
      const details = page.getByLabel("Local Models Provider Details");
      await details.getByRole("switch", { name: "Show nomic-embed-text" }).waitFor();
      assert.equal(await details.locator("[data-model-row]").count(), 5, where);
      assert.equal(await state(details, "llama-4-scout"), "false", where);
      await details.getByRole("switch", { name: "Show llama-4-scout" }).click();
      await page.waitForFunction(() => Boolean(window.saved));
      assert.deepEqual(await page.evaluate(() => window.saved.hidden_models), ["nomic-embed-text"], where);
      assert.equal(await state(details, "llama-4-scout"), "true", where);
      await details.getByRole("button", { name: "Set qwen3-coder-30b as default" }).click();
      await page.waitForFunction(() => window.saved?.model === "qwen3-coder-30b");
      assert.equal(await details.getByRole("switch", { name: "Show qwen3-coder-30b" }).isDisabled(), true, where);
      assert.equal(await details.getByRole("switch", { name: "Show qwen3-32b" }).isDisabled(), false, where);
      await details.getByRole("switch", { name: "Show qwen3-coder-30b" }).scrollIntoViewIfNeeded();
      await fits(page, width, '[aria-label="Local Models Provider Details"]');
      if (shots) await page.screenshot({ path: path.join(shots, `providers-${theme}-${width}.png`) });
    }
  }
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS model switches in Add Provider and Provider details at 390, 820, 1280px in dark and light${shots ? `; shots in ${shots}` : ""}`);
} finally {
  await browser?.close();
  await vite.close();
}
