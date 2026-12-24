// Open the bundled phone app's demo and cover part of the screen the way an iPhone keyboard does (#3319).
// Run from this directory's parent with:
//   node tests/phonelink-store-keyboard-3319-browser-proof.mjs [screenshot-dir]
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const origin = "http://phone.test";
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };

const build = spawnSync("npm", ["run", "build:store"], { cwd: frontendRoot, encoding: "utf8" });
assert.equal(build.status, 0, `npm run build:store failed\n${build.stdout}\n${build.stderr}`);
await mkdir(screenshotDir, { recursive: true });

const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});
try {
  for (const screen of [{ width: 390, height: 844 }, { width: 820, height: 1180 }]) {
    const context = await browser.newContext({ viewport: screen, isMobile: true, hasTouch: true });
    const page = await context.newPage();
    await page.route(`${origin}/**`, async (route) => {
      const file = path.join(mobileRoot, new URL(route.request().url()).pathname);
      const body = await readFile(file).catch(() => null);
      await route.fulfill(body ? { body, contentType: types[path.extname(file)] ?? "application/octet-stream" } : { status: 404 });
    });
    // An iPhone keyboard leaves the page's own height alone and only shrinks and moves the visible area.
    await page.addInitScript(() => {
      const visible = Object.assign(new EventTarget(), { height: innerHeight, offsetTop: 0, offsetLeft: 0, scale: 1 });
      Object.defineProperty(window, "visualViewport", { value: visible });
      window.showOnly = (height, offsetTop) => {
        Object.assign(visible, { height, offsetTop });
        visible.dispatchEvent(new Event("resize"));
      };
    });
    await page.goto(`${origin}/index.html?demo`);
    const box = page.locator("textarea.aui-composer-input");
    const header = page.locator("#app-main-pane header").first();
    await box.waitFor({ timeout: 60_000 });
    const edges = async () => {
      const [first, last] = [await header.boundingBox(), await box.boundingBox()];
      assert.ok(first && last, "the header and the message box are on screen");
      return { top: first.y, bottom: last.y + last.height };
    };

    const open = await edges();
    const keyboard = { height: Math.round(screen.height * 0.6), offsetTop: 40 };
    await page.evaluate(({ height, offsetTop }) => window.showOnly(height, offsetTop), keyboard);
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(screenshotDir, `keyboard-${screen.width}.png`) });
    const typing = await edges();
    const visibleEnd = keyboard.offsetTop + keyboard.height;
    assert.ok(typing.bottom <= visibleEnd, `the keyboard covers the message box: it ends at ${typing.bottom}, the keyboard starts at ${visibleEnd}`);
    assert.ok(typing.top >= keyboard.offsetTop, `the header is scrolled away: it starts at ${typing.top}, the visible area at ${keyboard.offsetTop}`);

    await page.evaluate((height) => window.showOnly(height, 0), screen.height);
    await page.waitForTimeout(300);
    assert.deepEqual(await edges(), open, "the app fills the screen again when the keyboard closes");
    await context.close();
    console.log(`PASS: message box and header stay above the keyboard at ${screen.width}x${screen.height}`);
  }
} finally {
  await browser.close();
}
