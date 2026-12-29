// Run: node tests/network-fast-arrows-2709-browser-proof.mjs <output-folder>
// Optional: CHROME_PATH selects Chromium. Vite serves the real NetworkPanel fixture; saves screenshots at 390, 820 and 1440px.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? path.join(root, "dist/network-fast-arrows-2709-proof"));
const vite = await createServer({
  root,
  configFile: path.join(root, "vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0 },
});
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: ["--no-sandbox"],
  });
  await mkdir(output, { recursive: true });

  for (const width of [390, 820, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 900 } });
    const response = await page.goto(`${origin}/tests/acceptance/network-fast-arrows-2709.html`, { waitUntil: "domcontentloaded" });
    assert.equal(response?.status(), 200, "Network proof fixture must load");
    const state = await page.evaluate(() => {
      const tabs = [...document.querySelectorAll('[role="tablist"][aria-label="Network sections"] [role="tab"]')];
      if (tabs.length !== 4) throw new Error(`Expected four Network tabs, found ${tabs.length}`);
      tabs[0].focus();
      // Keep all three key events in this browser task so Radix's deferred focus cannot run between them.
      for (let index = 0; index < 3; index += 1) {
        document.activeElement?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
      }
      return {
        focusedIndex: tabs.indexOf(document.activeElement),
        focusedLabel: document.activeElement?.textContent?.trim(),
      };
    });
    assert.equal(state.focusedIndex, 3, `Three rapid ArrowRight presses should focus Knocks at ${width}px: ${JSON.stringify(state)}`);
    assert.equal(state.focusedLabel, "Knocks");
    await page.waitForFunction(() => {
      const tabs = [...document.querySelectorAll('[role="tablist"][aria-label="Network sections"] [role="tab"]')];
      return tabs[3]?.getAttribute("aria-selected") === "true";
    }, null, { timeout: 5000 });
    assert.equal(await page.getByRole("tab", { name: "Knocks" }).getAttribute("aria-selected"), "true");
    await page.screenshot({ path: path.join(output, `network-fast-arrows-2709-${width}.png`), animations: "disabled", fullPage: true });
    await page.close();
  }
  console.log("PASS: three rapid ArrowRight events focus and select Network > Knocks at 390, 820 and 1440px");
} finally {
  await browser?.close();
  await vite.close();
}
