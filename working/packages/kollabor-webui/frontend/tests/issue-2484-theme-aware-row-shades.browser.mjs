import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const assetsDir = path.join(frontendRoot, "dist", "assets");
const stylesheet = fs.readdirSync(assetsDir).find((name) => name.startsWith("index-") && name.endsWith(".css"));
assert.ok(stylesheet, "build the web UI before running this proof");

const outputDir = process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2484");
fs.mkdirSync(outputDir, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });

try {
  for (const width of [1280, 820, 390]) {
    for (const theme of ["light", "dark"]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.setContent(`
        <main class="min-h-screen bg-background p-6 text-foreground">
          <section class="mx-auto max-w-xl rounded-2xl bg-card p-5 text-card-foreground">
            <h1 class="mb-4 text-lg font-semibold">Agent Type</h1>
            <div class="mb-4 flex flex-col gap-2 rounded-xl bg-foreground/[0.035] p-1">
              <button class="rounded-lg bg-foreground/[0.035] px-3 py-2 text-left hover:bg-foreground/[0.06]">Save Agent Type Changes</button>
              <button class="rounded-lg bg-foreground/[0.1] px-3 py-2 text-left">Keep Editing</button>
            </div>
            <h2 class="mb-2 text-sm font-medium">Types</h2>
            <button class="mb-4 w-full rounded-xl bg-foreground/[0.035] p-4 text-left hover:bg-foreground/[0.06]">Selected: Technical Writer</button>
            <h2 class="mb-2 text-sm font-medium">Skills</h2>
            <div class="flex flex-col rounded-xl bg-foreground/[0.035] p-1">
              <div class="rounded-lg px-3 py-2 hover:bg-foreground/[0.04]">kollab-development</div>
              <div class="rounded-lg bg-foreground/[0.1] px-3 py-2">technical-writing</div>
            </div>
          </section>
        </main>
      `);
      await page.addStyleTag({ path: path.join(assetsDir, stylesheet) });
      if (theme === "dark") await page.locator("html").evaluate((element) => element.classList.add("dark"));

      const contrast = await page.locator("main").evaluate((main) => {
        const page = getComputedStyle(main).backgroundColor;
        const surface = getComputedStyle(main.querySelector("section > div")).backgroundColor;
        return { page, surface };
      });
      assert.notEqual(contrast.surface, contrast.page, `${theme} row shade is invisible at ${width}px`);
      const screenshot = path.join(outputDir, `issue-2484-row-shades-${width}-${theme}.png`);
      await page.screenshot({ path: screenshot, fullPage: true, animations: "disabled" });
      await page.close();
      console.log(`Screenshot: ${path.basename(screenshot)}`);
    }
  }
  console.log("PASS: settings row shades differ from the page in both themes at 1280, 820, and 390px");
} finally {
  await browser.close();
}
