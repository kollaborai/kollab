// Add Provider's API-provider search (#2344), in a real browser: results fit the dialog,
// picking one fills the Connect step, and nothing overflows at 390, 820 and 1280px in
// both themes. Fake API, no engine.
// Run: node tests/add-provider-more-2344.browser.mjs (CHROME_PATH picks the browser;
// ADD_PROVIDER_MORE_SHOTS=<dir> writes screenshots).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.env.ADD_PROVIDER_MORE_SHOTS;
const errors = [];
const cacheDir = await mkdtemp(path.join(tmpdir(), "kollab-add-provider-more-2344-vite-"));
let vite;
let browser;
const fits = (page, width) => page.evaluate(() => {
  const dialog = document.querySelector('[role="dialog"]');
  const box = dialog.getBoundingClientRect();
  const inside = [...dialog.querySelectorAll("button, input")].every((el) => {
    const r = el.getBoundingClientRect();
    return r.width === 0 || (r.left >= box.left - 0.5 && r.right <= box.right + 0.5);
  });
  return { inside, documentWidth: document.documentElement.scrollWidth };
}).then((seen) => {
  assert.ok(seen.documentWidth <= width, `page overflows at ${width}px (${seen.documentWidth})`);
  assert.ok(seen.inside, `a control leaves the dialog at ${width}px`);
});

try {
  vite = await createServer({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    configLoader: "runner",
    cacheDir,
    optimizeDeps: { entries: ["tests/acceptance/add-provider-more-2344.fixture.tsx"] },
    clearScreen: false,
    logLevel: "error",
    server: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  await vite.listen();
  const origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") errors.push(`${message.text()} ${message.location()?.url ?? ""}`); });

  for (const theme of ["dark", "light"]) {
    for (const width of [390, 820, 1280]) {
      const where = `${theme} ${width}px`;
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${origin}/tests/acceptance/add-provider-more-2344.html`, { waitUntil: "commit" });
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      const search = page.getByLabel("More API providers");
      try {
        await search.waitFor({ state: "visible", timeout: 90_000 });
      } catch (error) {
        throw new Error(`Add Provider fixture did not render (${where}); browser errors: ${errors.join(" | ") || "none"}`, { cause: error });
      }
      await search.fill("de");
      await page.getByRole("button", { name: /DeepSeek/ }).waitFor();
      // The search sits at the bottom of step 1: the last match must be visible without scrolling by hand.
      await page.waitForFunction(() => {
        const viewport = document.querySelector("[data-dialog-scroll-viewport]").getBoundingClientRect();
        const last = [...document.querySelectorAll("button")].find((el) => el.textContent?.startsWith("DeepSeek")).getBoundingClientRect();
        return last.top >= viewport.top && last.bottom <= viewport.bottom + 0.5;
      }, null, { timeout: 5000 });
      await fits(page, width);
      if (shots) {
        await mkdir(shots, { recursive: true });
        await page.screenshot({ path: path.join(shots, `search-${theme}-${width}.png`) });
      }
      await search.fill("gro");
      await page.getByRole("button", { name: /Groq/ }).click();
      await page.getByRole("button", { name: "Next" }).click();
      assert.equal(await page.getByLabel("Name").inputValue(), "Groq", where);
      await page.getByRole("button", { name: "Next" }).click();
      assert.equal(await page.getByLabel("Base URL").inputValue(), "https://api.groq.com/openai/v1", where);
      assert.equal(await page.locator('label[for="provider-api-key"]').textContent(), "API Key", where);
      await fits(page, width);
      if (shots) await page.screenshot({ path: path.join(shots, `connect-${theme}-${width}.png`) });
    }
  }
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS API-provider search and Groq Connect step at 390, 820, 1280px in dark and light${shots ? `; shots in ${shots}` : ""}`);
} finally {
  await browser?.close();
  await vite?.close();
  await rm(cacheDir, { recursive: true, force: true });
}
