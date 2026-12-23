// Regression proof for #2326: a reduced-motion Gem Lab keeps the Classic look
// instead of rotating routines. Run with: node tests/gem-reduced-motion-2326.browser.mjs <outDir>
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (!out) throw new Error("Pass an output directory for the browser proof.");
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "site");
await build({
  root: frontend,
  configFile: path.join(frontend, "vite.config.ts"),
  logLevel: "warn",
  build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(frontend, "gem-lab.html") } },
});

const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const server = http.createServer((req, res) => {
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://local").pathname));
  if (!file.startsWith(site) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return res.writeHead(404).end();
  res.setHeader("Content-Type", types[path.extname(file)] ?? "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath() });
try {
  const context = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=routines&mode=busy`, { waitUntil: "load" });
  await page.waitForFunction(() => document.querySelectorAll("canvas").length > 1);
  await page.evaluate(() => new Promise((resolve) => {
    let frames = 0;
    const next = () => (++frames >= 10 ? resolve() : requestAnimationFrame(next));
    next();
  }));
  assert.equal(await page.evaluate(() => matchMedia("(prefers-reduced-motion: reduce)").matches), true);
  const snapshots = () => page.evaluate(() => [...document.querySelectorAll("canvas")]
    .filter((canvas) => {
      const box = canvas.getBoundingClientRect();
      return box.width > 0 && box.bottom > 0 && box.top < innerHeight;
    })
    .map((canvas) => canvas.toDataURL()));
  const initial = await snapshots();
  assert.ok(initial.length > 0, "the routine view has visible gem canvases");
  await page.evaluate(() => new Promise((resolve) => {
    let frames = 0;
    const next = () => (++frames >= 660 ? resolve() : requestAnimationFrame(next));
    next();
  }));
  assert.deepEqual(await snapshots(), initial, "reduced motion keeps each visible gem on its Classic look");
  console.log(`PASS: ${initial.length} visible routine canvases stayed on Classic for 11 seconds with reduced motion enabled`);
  await context.close();
} finally {
  await browser.close();
  server.close();
}
