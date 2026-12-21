// Capture the Mic Feedback squeal at peak intensity on both page colors.
// node tests/issue-2419-mic-feedback.browser.mjs <output directory>
// CHROME_PATH selects a Chromium executable.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
assert.ok(process.argv[2], "Pass an output directory for the screenshots");
const out = path.resolve(process.argv[2]);
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "gem-lab-build");
if (!process.env.SKIP_BUILD) await build({ root: frontend, configFile: path.join(frontend, "vite.config.ts"), logLevel: "warn", build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(frontend, "gem-lab.html") } } });
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
const server = http.createServer((req, res) => {
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
  res.setHeader("Content-Type", types[path.extname(file)] ?? "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath() });
try {
  for (const theme of ["light", "dark"]) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.addInitScript(() => {
      const stroke = CanvasRenderingContext2D.prototype.stroke;
      CanvasRenderingContext2D.prototype.stroke = function (...args) {
        stroke.apply(this, args);
        if (window.__captureFeedback && !window.__feedbackCaptured && this.canvas.closest('[data-routine="feedback"]') && String(this.strokeStyle).includes("160, 100, 0")) {
          window.__feedbackCaptured = this.canvas.toDataURL();
        }
      };
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=routines&mode=talking&size=180`);
    if (theme === "light") await page.getByRole("button", { name: "Light", exact: true }).evaluate((button) => button.click());
    const tile = page.locator('[data-routine="feedback"]');
    await tile.evaluate((element) => element.scrollIntoView({ block: "center", inline: "center" }));
    await page.evaluate(() => { const avatar = [...window.gemEngine.avatars].find((a) => a.canvas.closest("[data-routine=feedback]")); if (!avatar) throw new Error("Mic Feedback avatar not mounted"); avatar.seed = 0; avatar.routine.since = performance.now() / 1000 - 2.6; avatar.routine.until = Infinity; window.__captureFeedback = true; });
    await page.waitForFunction(() => typeof window.__feedbackCaptured === "string");
    await tile.locator("canvas").evaluate((canvas) => { const image = document.createElement("img"); image.src = window.__feedbackCaptured; image.style.cssText = canvas.style.cssText; image.className = canvas.className; canvas.parentElement.appendChild(image); });
    const rect = await tile.boundingBox();
    assert.ok(rect);
    await page.screenshot({ path: path.join(out, `mic-feedback-${theme}.png`), clip: { x: Math.max(0, rect.x - 100), y: Math.max(0, rect.y - 100), width: rect.width + 200, height: rect.height + 200 } });
    await page.close();
  }
} finally {
  await browser.close();
  server.close();
}
console.log("PASS: Mic Feedback screenshots captured in light and dark");
