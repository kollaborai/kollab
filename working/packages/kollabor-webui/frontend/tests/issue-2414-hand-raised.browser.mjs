// Capture Hand Raised in Gem Lab at sidebar and lab sizes.
// Run: node tests/issue-2414-hand-raised.browser.mjs <output-directory>
// CHROME_PATH may select the Chromium executable.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = path.resolve(process.argv[2] || "");
assert.ok(process.argv[2], "pass an output directory");
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "gem-lab-build");
await build({ root: frontend, configFile: path.join(frontend, "vite.config.ts"), logLevel: "warn", build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(frontend, "gem-lab.html") } } });
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
const server = http.createServer((req, res) => {
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return res.writeHead(404).end();
  res.setHeader("Content-Type", types[path.extname(file)] || "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath() });
try {
  for (const [width, size] of [[820, 96], [390, 96], [390, 32]]) {
    const page = await browser.newPage({ viewport: { width, height: 900 }, deviceScaleFactor: 1 });
    await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=routines&mode=stuck&hat=none&season=none&size=${size}`);
    const tile = page.locator('[data-routine="hand-raised"]');
    await tile.scrollIntoViewIfNeeded();
    // Allow the routine's entrance animation to finish on actual animation frames.
    await page.evaluate(() => new Promise((resolve) => {
      const start = performance.now();
      const frame = (now) => now - start >= 1200 ? resolve() : requestAnimationFrame(frame);
      requestAnimationFrame(frame);
    }));
    await tile.screenshot({ path: path.join(out, `hand-raised-${width}-${size}.png`) });
    await page.close();
  }
  console.log("PASS: Hand Raised screenshots at 820/96, 390/96 and 390/32");
} finally {
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
}
