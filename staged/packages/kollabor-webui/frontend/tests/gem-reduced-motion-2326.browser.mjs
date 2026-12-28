// Regression proof for #2326: with reduced motion the gems of the Gem Lab play no routine, which is the Classic look,
// and hold still. Checked from the start, and when it is switched on while routines play.
// Run with: node tests/gem-reduced-motion-2326.browser.mjs <outDir>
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
const frames = (page, count) => page.evaluate((n) => new Promise((resolve) => {
  let seen = 0;
  const next = () => (++seen >= n ? resolve() : requestAnimationFrame(next));
  next();
}), count);

async function openRoutines(reducedMotion) {
  const page = await browser.newPage({ reducedMotion, viewport: { width: 1440, height: 900 } });
  await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=routines&mode=busy`, { waitUntil: "load" });
  await page.waitForFunction(() => [...window.gemEngine.avatars].filter((gem) => gem.visible && gem.lastRender).length > 1);
  return page;
}

/** The routine that each gem on screen plays, as the engine picked it; null is Classic, standing still. */
const routines = (page) => page.evaluate(() => [...window.gemEngine.avatars].filter((gem) => gem.visible).map((gem) => gem.play?.r.id ?? null));
const pictures = (page) => page.evaluate(() => [...window.gemEngine.avatars].filter((gem) => gem.visible).map((gem) => gem.canvas.toDataURL()));

async function staysClassic(page, when) {
  await page.waitForFunction(() => matchMedia("(prefers-reduced-motion: reduce)").matches && [...window.gemEngine.avatars].every((gem) => !gem.visible || !gem.dirty));
  await frames(page, 10);
  const initial = await pictures(page);
  await frames(page, 660);
  // A routine that is frozen holds still too, so the engine has to say that there is none.
  assert.deepEqual([...new Set(await routines(page))], [null], `reduced motion ${when}: no gem plays a routine`);
  assert.deepEqual(await pictures(page), initial, `reduced motion ${when}: each gem on screen holds still`);
  console.log(`${initial.length} gems on screen stayed on Classic for 660 frames with reduced motion ${when}`);
  await page.close();
}

try {
  await staysClassic(await openRoutines("reduce"), "from the start");

  const page = await openRoutines("no-preference");
  await page.waitForFunction(() => [...window.gemEngine.avatars].every((gem) => !gem.visible || gem.play?.c.u > 1));
  const playing = await routines(page);
  assert.ok(playing.filter((id) => id !== "classic").length > 1, `routines play before the switch: ${playing}`);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await staysClassic(page, `switched on while ${new Set(playing).size} routines played`);
  console.log("PASS");
} finally {
  await browser.close();
  server.close();
}
