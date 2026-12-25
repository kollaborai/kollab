// Issue #1444: show narrow plugin palette and failure-title wrapping with the production CSS.
// Run after `npm run build`: node tests/issue-1444-plugin-overflow.browser.mjs dist
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const output = path.resolve(process.argv[2] ?? "dist");
const assets = path.join(output, "assets");
const stylesheet = readdirSync(assets).find((name) => /^index-.*\.css$/.test(name));
assert.ok(stylesheet, `No production stylesheet found in ${assets}`);
const css = readFileSync(path.join(assets, stylesheet), "utf8");
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 520 } });
  await page.setContent(`<!doctype html><html><head><style>${css}</style></head><body class="bg-background p-4 text-foreground">
    <main class="mx-auto w-full max-w-sm space-y-8">
      <section aria-label="Plugin slash command palette" class="w-full overflow-hidden rounded-2xl bg-popover p-2">
        <button class="group flex w-full min-w-0 overflow-hidden items-center gap-3 rounded-xl px-2.5 py-2 text-left">
          <span class="min-w-0 flex-1 truncate font-medium">${"plugin".repeat(28)}</span>
          <span data-slash-name class="min-w-0 max-w-[45%] truncate font-mono text-[0.625rem]">/${"plugin".repeat(28)}</span>
        </button>
      </section>
      <section aria-label="Plugin render failure" class="w-full rounded-2xl bg-popover p-4">
        <p data-failure-title class="font-medium break-words">${"plugin".repeat(28)} Failed to Render</p>
      </section>
    </main>
  </body></html>`);
  const layout = await page.evaluate(() => {
    const slashName = document.querySelector("[data-slash-name]");
    const title = document.querySelector("[data-failure-title]");
    const titleStyle = getComputedStyle(title);
    return {
      pageScrollWidth: document.documentElement.scrollWidth,
      pageClientWidth: document.documentElement.clientWidth,
      slashClientWidth: slashName.clientWidth,
      slashScrollWidth: slashName.scrollWidth,
      titleHeight: title.getBoundingClientRect().height,
      titleLineHeight: Number.parseFloat(titleStyle.lineHeight),
    };
  });
  assert.ok(layout.pageScrollWidth <= layout.pageClientWidth, "long plugin text overflows the narrow viewport");
  assert.ok(layout.slashScrollWidth > layout.slashClientWidth, "long slash token is not clipped within its row");
  assert.ok(layout.titleHeight > layout.titleLineHeight, "long failure title did not wrap");
  await page.screenshot({ path: path.join(output, "issue-1444-plugin-overflow.png"), fullPage: true });
  console.log("PASS: narrow palette and failure title fit; screenshot issue-1444-plugin-overflow.png");
} finally {
  await browser.close();
}
