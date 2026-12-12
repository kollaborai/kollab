// Add Provider's OpenCode and Antigravity CLI harness tiles (#2345), in a real browser: both
// tiles can be picked, each fills its own `acp` command on the Connect step, and nothing
// overflows at 390, 820 and 1280px in both themes. Fake API, no engine.
// Run: node tests/add-provider-harnesses-2345.browser.mjs (CHROME_PATH picks the browser;
// ADD_PROVIDER_HARNESS_SHOTS=<dir> writes screenshots).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.env.ADD_PROVIDER_HARNESS_SHOTS;
const errors = [];

const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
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
  await vite.listen();
  const origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error") errors.push(`${message.text()} ${message.location()?.url ?? ""}`); });

  for (const theme of ["dark", "light"]) {
    for (const width of [390, 820, 1280]) {
      for (const [label, command] of [["OpenCode", "opencode"], ["Antigravity CLI", "agy"]]) {
        const where = `${label} ${theme} ${width}px`;
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`${origin}/tests/acceptance/add-provider-harnesses-2345.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
        await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
        const tile = page.getByRole("button", { name: new RegExp(`^${label}`) });
        await tile.waitFor();
        assert.equal(await tile.isDisabled(), false, where);
        await tile.click();
        assert.equal(await tile.getAttribute("aria-pressed"), "true", where);
        await fits(page, width);
        if (shots && label === "OpenCode") {
          await mkdir(shots, { recursive: true });
          await page.screenshot({ path: path.join(shots, `tiles-${theme}-${width}.png`) });
        }
        await page.getByRole("button", { name: "Next" }).click();
        assert.equal(await page.getByLabel("Name").inputValue(), label, where);
        await page.getByRole("button", { name: "Next" }).click();
        assert.equal(await page.getByLabel("Command").inputValue(), command, where);
        assert.equal(await page.getByLabel("Arguments").inputValue(), "acp", where);
        await fits(page, width);
        if (shots && label === "Antigravity CLI") await page.screenshot({ path: path.join(shots, `connect-${theme}-${width}.png`) });
      }
    }
  }
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS OpenCode and Antigravity CLI tiles and Connect step at 390, 820, 1280px in dark and light${shots ? `; shots in ${shots}` : ""}`);
} finally {
  await browser?.close();
  await vite.close();
}
