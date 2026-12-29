// Add Provider's OpenCode and Antigravity CLI harness tiles (#2345), in a real browser: both
// tiles can be picked, each fills its own `acp` command on the Connect step, and nothing
// overflows at 390, 820 and 1440px in both themes. Fake API, no engine.
// Run from the frontend: node tests/add-provider-harnesses-2345.browser.mjs [output-folder]
// Vite uses its runner loader and a temporary cache, so the proof also runs from a read-only checkout.
// Omit the output folder to assert behavior without screenshots. CHROME_PATH selects a browser;
// ADD_PROVIDER_HARNESS_SHOTS is an alternate output-folder switch.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = process.argv[2] ?? process.env.ADD_PROVIDER_HARNESS_SHOTS;
const shots = outputDir ? path.resolve(outputDir) : undefined;
const cacheRoot = await mkdtemp(path.join(os.tmpdir(), "kollab-add-provider-harnesses-2345-vite-"));
const errors = [];
const capture = async (page, name) => {
  if (!shots) return;
  await page.screenshot({ path: path.join(shots, name), animations: "disabled" });
};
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

let server;
let browser;
try {
  if (shots) await mkdir(shots, { recursive: true });
  const vite = await openVite({
    cacheDir: path.join(cacheRoot, "cache"),
    configLoader: "runner",
    optimizeDeps: { entries: ["tests/acceptance/add-provider-harnesses-2345.fixture.tsx"], exclude: ["@aliimam/icons"] },
  });
  server = vite.server;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) errors.push(`${message.text()} ${message.location()?.url ?? ""}`); });

  for (const theme of ["dark", "light"]) {
    for (const width of [390, 820, 1440]) {
      for (const [label, command] of [["OpenCode", "opencode"], ["Antigravity CLI", "agy"]]) {
        const where = `${label} ${theme} ${width}px`;
        const slug = label === "OpenCode" ? "opencode" : "antigravity";
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`${vite.baseUrl}/tests/acceptance/add-provider-harnesses-2345.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
        await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
        const tile = page.getByRole("button", { name: new RegExp(label) });
        await tile.waitFor();
        assert.equal(await tile.isDisabled(), false, where);
        await tile.click();
        assert.equal(await tile.getAttribute("aria-pressed"), "true", where);
        await fits(page, width);
        await capture(page, `tiles-${slug}-${theme}-${width}.png`);

        await page.getByRole("button", { name: "Next" }).click();
        assert.equal(await page.getByLabel("Name").inputValue(), label, where);
        await page.getByRole("button", { name: "Next" }).click();
        assert.equal(await page.getByLabel("Command").inputValue(), command, where);
        assert.equal(await page.getByLabel("Arguments").inputValue(), "acp", where);
        await fits(page, width);
        await capture(page, `connect-${slug}-${theme}-${width}.png`);
      }
    }
  }
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS OpenCode and Antigravity CLI tiles and populated Connect fields at 390, 820, 1440px in dark and light${shots ? `; screenshots in ${shots}` : " (no screenshots requested)"}`);
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheRoot, { recursive: true, force: true });
}
