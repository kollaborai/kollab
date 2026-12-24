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
    const context = await browser.newContext({ viewport: screen, isMobile: true, hasTouch: true, reducedMotion: "reduce" });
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
    const bar = page.locator(".kollab-phone-banner");
    // The demo draws its page again once its chat has loaded, so read the edges until they hold still.
    const edges = async () => {
      let last;
      for (let tries = 0; tries < 100; tries += 1) {
        const [first, end, below] = [await header.boundingBox(), await box.boundingBox(), await bar.boundingBox()];
        const now = first && end && below ? { top: first.y, bottom: end.y + end.height, bar: below.y } : undefined;
        if (now && last && now.top === last.top && now.bottom === last.bottom && now.bar === last.bar) return now;
        last = now;
        await page.waitForTimeout(100);
      }
      return assert.fail("the header, the message box and the bar are not on screen, or never stop moving");
    };

    const open = await edges();
    const height = Math.round(screen.height * 0.6);
    // The last one is an iPhone: it scrolls by the whole keyboard, which puts the demo's bar right on top of it (#3414).
    for (const offsetTop of [0, 40, screen.height - height]) {
      await page.evaluate(([height, offsetTop]) => window.showOnly(height, offsetTop), [height, offsetTop]);
      await page.waitForTimeout(300);
      const typing = await edges();
      await page.screenshot({ path: path.join(screenshotDir, `keyboard-${screen.width}.png`) });
      const visibleEnd = Math.min(offsetTop + height, typing.bar);
      assert.ok(typing.bottom <= visibleEnd, `the message box is covered: it ends at ${typing.bottom}, the keyboard or the bar starts at ${visibleEnd} (scrolled by ${offsetTop})`);
      assert.ok(typing.top >= offsetTop, `the header is scrolled away: it starts at ${typing.top}, the visible area at ${offsetTop}`);
    }

    await page.evaluate((height) => window.showOnly(height, 0), screen.height);
    await page.waitForTimeout(300);
    assert.deepEqual(await edges(), open, "the app fills the screen again when the keyboard closes");
    await context.close();
    console.log(`PASS: message box and header stay above the keyboard at ${screen.width}x${screen.height}`);
  }
} finally {
  await browser.close();
}
