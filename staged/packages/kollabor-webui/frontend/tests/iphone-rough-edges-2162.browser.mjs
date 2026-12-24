// Run after `npm run build`: node tests/iphone-rough-edges-2162.browser.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchAcceptanceBrowser } from "./learn-browser-acceptance.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? "dist/iphone-rough-edges-proof");
await fs.mkdir(output, { recursive: true });
const assets = path.join(frontendRoot, "dist", "assets");
const cssFile = (await fs.readdir(assets)).find((file) => file.startsWith("index-") && file.endsWith(".css"));
assert.ok(cssFile, "production CSS must exist; run npm run build first");
const css = await fs.readFile(path.join(assets, cssFile), "utf8");
const appSource = await fs.readFile(path.join(frontendRoot, "src", "App.tsx"), "utf8");
const sessionLabelClasses = appSource.match(/<span className="([^"]+)" aria-label={sessionLabel}>/)?.[1];
assert.ok(sessionLabelClasses, "mobile session heading classes must exist in App.tsx");
const sessionLabel = "A session name that is much longer than the available header width";
const browser = await launchAcceptanceBrowser();

try {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 1,
    isMobile: true,
    hasTouch: true,
  });
  const page = await context.newPage();
  await page.setContent(`<!doctype html>
    <html lang="en"><head><meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, interactive-widget=resizes-content"><style>${css}</style></head>
    <body class="dark m-0 overflow-hidden">
      <div id="shell" class="group/sidebar-wrapper safe-top safe-sides flex w-full flex-col bg-muted/40 dark:bg-black" style="height:var(--visual-viewport-height,100svh);--visual-viewport-height:844px;--safe-top:16px;--safe-left:24px;--safe-right:18px;--safe-bottom:20px">
        <main class="flex min-h-0 flex-1 flex-col overflow-hidden">
          <header class="flex min-h-12 shrink-0 items-center px-3 py-1.5">
            <span id="session-label" class="${sessionLabelClasses}" aria-label="${sessionLabel}">${sessionLabel}</span>
          </header>
          <section class="flex min-h-0 flex-1 flex-col justify-end gap-3 p-3">
            <div class="group/menu-item relative flex items-center">
              <button class="h-11 min-h-11 w-full text-left">Session row</button>
              <button id="row-action" class="group-focus-within/menu-item:opacity-100 group-hover/menu-item:opacity-100 [@media(hover:hover)_and_(pointer:fine)_and_(min-width:768px)]:opacity-0 absolute right-2 min-h-11 min-w-11">⋯</button>
            </div>
            <label class="flex flex-col gap-2 text-xs">Message
              <textarea id="composer" class="aui-composer-input min-h-16 w-full rounded-md bg-muted/50 p-3 text-xs">Draft message</textarea>
            </label>
            <footer id="composer-footer" class="safe-bottom flex flex-col gap-4 bg-background">
              <button class="min-h-11 min-w-11">Send</button>
            </footer>
          </section>
        </main>
      </div>
      <script>window.__openKeyboard = () => { document.querySelector('#shell').style.setProperty('--visual-viewport-height', '520px'); window.dispatchEvent(new Event('visualViewportResize')); };</script>
    </body></html>`);

  const inputFontSize = await page.locator("#composer").evaluate((element) => getComputedStyle(element).fontSize);
  const mediaState = await page.evaluate(() => ({
    width: innerWidth,
    coarse: matchMedia("(pointer: coarse)").matches,
    narrow: matchMedia("(max-width: 767px)").matches,
  }));
  assert.equal(inputFontSize, "16px", `touch text controls must not trigger iOS focus zoom (${JSON.stringify(mediaState)})`);
  const meta = await page.locator('meta[name="viewport"]').getAttribute("content");
  assert.match(meta ?? "", /interactive-widget=resizes-content/);
  assert.doesNotMatch(meta ?? "", /user-scalable\s*=\s*no/i);
  assert.equal(await page.locator("#row-action").evaluate((element) => getComputedStyle(element).opacity), "1");
  const headerLabel = await page.locator("#session-label").evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
    text: element.textContent,
  }));
  assert.equal(headerLabel.text, sessionLabel);
  assert.ok(headerLabel.clientWidth > 0 && headerLabel.scrollWidth <= headerLabel.clientWidth, "the full session heading must wrap instead of clipping");
  const insets = await page.locator("#shell").evaluate((element) => {
    const shell = getComputedStyle(element);
    const footer = getComputedStyle(document.querySelector("#composer-footer"));
    return [shell.paddingLeft, shell.paddingRight, footer.paddingBottom];
  });
  assert.deepEqual(insets, ["24px", "18px", "36px"], "shell and composer must respect the safe-area insets");
  for (const selector of ["#row-action", "#composer-footer button"]) {
    const box = await page.locator(selector).boundingBox();
    assert.ok(box && box.width >= 44 && box.height >= 44, `${selector} must have a 44px touch target`);
  }

  await page.evaluate(() => window.__openKeyboard());
  await page.waitForFunction(() => getComputedStyle(document.querySelector("#shell")).height === "520px");
  const composer = await page.locator("#composer-footer").boundingBox();
  assert.ok(composer && composer.y + composer.height <= 520, "composer remains above the software keyboard");
  await page.screenshot({ path: path.join(output, "iphone-rough-edges-2162.png"), fullPage: true });
  console.log("PASS: phone viewport, touch controls, and keyboard fixture; screenshot iphone-rough-edges-2162.png");
  await context.close();
} finally {
  await browser.close();
}
