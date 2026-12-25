// Proof: node tests/issue-2413-temple-tap.browser.mjs <output directory>
// CHROME_PATH optionally selects a Chromium executable.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
assert.ok(process.argv[2], "Pass an output directory");
const out = path.resolve(process.argv[2]);
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "lab-build");
await build({ root: frontend, configFile: path.join(frontend, "vite.config.ts"), logLevel: "warn", build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(frontend, "gem-lab.html") } } });
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" };
const server = http.createServer((req, res) => {
  if (req.url === "/favicon.ico") return res.writeHead(204).end();
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
  res.setHeader("Content-Type", types[path.extname(file)] ?? "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath(), args: ["--enable-webgl", "--use-gl=angle", "--use-angle=swiftshader"] });
try {
  for (const width of [390, 820, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 }, deviceScaleFactor: 1 });
    await page.addInitScript(() => {
      const original = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
        const result = original.call(this, text, ...args);
        if (text === "hmm" && this.globalAlpha > 0.9) { this.canvas.dataset.hmmVisible = "yes"; window.gemEngine.still = true; }
        return result;
      };
    });
    page.on("pageerror", (error) => console.error("pageerror", error));
    page.on("console", (message) => { if (message.type() === "error") console.error("console", message.text()); });
    await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=routines&mode=thinking&hat=santa`);
    const tile = page.locator('[data-routine="temple-tap"]');
    await tile.scrollIntoViewIfNeeded();
    await page.evaluate(() => {
      const target = document.querySelector('[data-routine="temple-tap"] canvas');
      for (const avatar of window.gemEngine.avatars) {
        if (avatar.canvas !== target) window.gemEngine.avatars.delete(avatar);
        else { avatar.visible = true; avatar.dirty = true; }
      }
      window.gemEngine.kick();
    });
    await tile.locator('canvas[data-hmm-visible="yes"]').waitFor({ timeout: 60000 });
    await tile.screenshot({ path: path.join(out, `temple-tap-${width}.png`), animations: "disabled" });
    await page.close();
  }
  console.log("Temple Tap screenshots saved at 390, 820 and 1440 px");
} finally {
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
}
