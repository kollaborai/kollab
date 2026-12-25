// Browser proof for #2326: the dev-only Gem Lab, built with the app's own vite config,
// shot at 1440, 820 and 390 wide in dark and light, per routine mode plus the hats and
// seasons views, plus a run of activity changes (a tool coming out or going away while the
// laptop slides in or out, or while a routine draws hands of its own). It fails on sideways
// overflow, a page or console error, or any gem drawing more than two hands in one frame.
//   node tests/gem-lab-2326.browser.mjs <outDir>
//   GEM_LAB_SCENARIOS=routines-busy,hats    only these scenarios (default: all)
// Every wait follows the page's own frames, its DOM or the engine's own state (window.gemEngine), never a clock.
//   CHROME_PATH=/path/to/chrome             browser binary (default: Playwright's Chromium)
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (!out) throw new Error("Pass an output directory for the screenshots.");
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "gem-lab-build");

const MODES = ["resting", "thinking", "busy", "reading", "talking", "done", "dreaming", "stuck", "error"];
const ALL = [...MODES.map((m) => [`routines-${m}`, `view=routines&mode=${m}`]), ["hats", "view=hats"], ["seasons", "view=seasons"], ["transitions", "view=hats"]];
// Each step holds long enough for the laptop to finish sliding and the salute to end. Every tool comes out of a mode
// that has routines with hands and goes away into it again. A gem that still puts a tool away picks no routine with
// hands, so each round starts from idle.
const TOOLS = ["tasking", "messaging", "searching"];
const CHANGES = ["typing", "speaking", "reading", "error"].flatMap((mode) => TOOLS.flatMap((tool) => ["idle", mode, tool, mode]));
const wanted = process.env.GEM_LAB_SCENARIOS?.split(",").map((s) => s.trim()).filter(Boolean);
const scenarios = wanted ? ALL.filter(([name]) => wanted.includes(name)) : ALL;
assert.ok(scenarios.length, `no scenario matches ${wanted}; pick from ${ALL.map(([n]) => n).join(", ")}`);
const SIZES = [[1440, 900], [820, 1180], [390, 844]];

await build({
  root: frontend,
  configFile: path.join(frontend, "vite.config.ts"),
  logLevel: "warn",
  build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(frontend, "gem-lab.html") } },
});

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".json": "application/json", ".wasm": "application/wasm" };
const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://x").pathname;
  if (url === "/favicon.ico") return res.writeHead(204).end(); // the lab has no icon; the browser asks anyway
  const file = path.join(site, decodeURIComponent(url));
  if (!file.startsWith(site) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return res.writeHead(404).end();
  res.setHeader("Content-Type", TYPES[path.extname(file)] ?? "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const base = `http://127.0.0.1:${server.address().port}/gem-lab.html`;

// A hand is a filled ellipse with the 0.042 x 0.027 proportions of routines/kit.ts hand() and
// gem-props.ts handAt(). The engine clears a gem's whole 2D canvas before each frame, so one
// clear closes one frame's count, and also counts the frame for the waits below.
const HAND_PROBE = `(() => {
  const P = CanvasRenderingContext2D.prototype, ratio = 0.042 / 0.027, stats = new Map(), frames = new Map();
  window.__frameCount = (c) => frames.get(c) ?? 0;
  window.__inView = (c) => { const r = c.getBoundingClientRect(); return r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; };
  const oB = P.beginPath, oE = P.ellipse, oF = P.fill, oC = P.clearRect;
  const flush = (s) => { s.max = Math.max(s.max, s.cur); s.cur = 0; };
  window.__handsMax = () => { let m = 0; for (const s of stats.values()) { flush(s); m = Math.max(m, s.max); } return m; };
  P.beginPath = function (...a) { this.__hand = false; return oB.apply(this, a); };
  P.ellipse = function (x, y, rx, ry, ...a) { if (ry > 0 && rx > 0.3 && Math.abs(rx / ry - ratio) < 1e-6) this.__hand = true; return oE.call(this, x, y, rx, ry, ...a); };
  P.fill = function (...a) { if (this.__hand) { let s = stats.get(this.canvas); if (!s) stats.set(this.canvas, (s = { cur: 0, max: 0 })); s.cur += 1; } return oF.apply(this, a); };
  P.clearRect = function (x, y, w, h) {
    if (x <= 0 && y <= 0 && w >= this.canvas.width * 0.9) {
      frames.set(this.canvas, (frames.get(this.canvas) ?? 0) + 1);
      const s = stats.get(this.canvas);
      if (s) flush(s);
    }
    return oC.call(this, x, y, w, h);
  };
})();`;

// Resolves once every gem canvas on screen has drawn `n` frames since the call. The time limit
// only catches a page that stopped drawing; it allows a second a frame for slow software rendering.
async function drawn(page, n, timeout = 30_000 + n * 1000) {
  await page.evaluate(() => { window.__mark = new Map([...document.querySelectorAll("canvas")].map((c) => [c, window.__frameCount(c)])); });
  await page.waitForFunction(
    (k) => [...document.querySelectorAll("canvas")].filter(window.__inView).every((c) => window.__frameCount(c) - (window.__mark.get(c) ?? 0) >= k),
    n,
    { timeout },
  );
}

// Resolves once the routine of every gem on screen was drawn to its end, by the engine's own clock: until the next one
// is due, or until the next celebration starts. Returns those routines with the seconds that were drawn.
async function playedThrough(page) {
  await page.evaluate(() => {
    const gems = [...window.gemEngine.avatars].filter((a) => a.play && window.__inView(a.canvas));
    window.__playing = gems.map((a) => ({ a, routine: `${a.play.mode}/${a.play.r.id}`, since: a.routine.since, drawn: 0 }));
  });
  await page.waitForFunction(
    () => window.__playing.map((p) => {
      if (p.a.routine.since !== p.since) return true;
      p.drawn = Math.max(p.drawn, p.a.play?.c.u ?? 0);
      return p.drawn >= p.a.routine.until - p.since;
    }).every(Boolean),
    undefined,
    { timeout: 600_000 },
  );
  return page.evaluate(() => window.__playing.map(({ routine, drawn }) => [routine, drawn]));
}

// The engine only draws a gem once it has been on screen, and a full-page shot does not scroll: scroll the page through
// once so every gem below the fold has drawn `frames` frames before the shot. With `played`, a map, each gem also plays
// its routine to the end, and the map gets the seconds drawn of each.
async function wakeAll(page, frames = 2, played = null) {
  const [total, step] = await page.evaluate(() => {
    window.__pass = new Map([...document.querySelectorAll("canvas")].map((c) => [c, window.__frameCount(c)]));
    return [document.documentElement.scrollHeight, innerHeight];
  });
  for (let y = 0; y < total; y += step) {
    await page.evaluate((top) => scrollTo(0, top), y);
    await drawn(page, frames);
    for (const [routine, seconds] of played ? await playedThrough(page) : []) played.set(routine, seconds);
  }
  // Every gem on the page, not only those on the first screen, drew its frames in this pass.
  const short = await page.evaluate(
    (k) => [...document.querySelectorAll("canvas")].filter((c) => c.getBoundingClientRect().width > 0 && window.__frameCount(c) - (window.__pass.get(c) ?? 0) < k).length,
    frames,
  );
  assert.equal(short, 0, `${short} gem canvases drew fewer than ${frames} frames while the page was scrolled through`);
  await page.evaluate(() => scrollTo(0, 0));
  await drawn(page, 2);
}

const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath() });
const failures = [];
let shots = 0;
try {
  for (const [name, query] of scenarios) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    await context.addInitScript(HAND_PROBE);
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(`pageerror ${String(e).slice(0, 200)}`));
    page.on("console", (m) => m.type() === "error" && errors.push(`console.error ${m.text().slice(0, 200)}`));
    page.on("response", (r) => r.status() >= 400 && errors.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`));
    await page.goto(`${base}?${query}`, { waitUntil: "load" });
    await page.waitForFunction(() => document.querySelectorAll("canvas").length > 0);
    let played = new Map(); // the first pass draws every routine to its end for the hand count; later passes only wake the gems
    const light = page.getByRole("button", { name: "Light", exact: true });
    if (name === "transitions") {
      await page.waitForFunction(() => window.gemEngine.avatars.size > 0);
      // The app's own picks: no pinned routine, and rolls that spread evenly over all of them. Then note who draws
      // hands of its own at the moment a tool comes out.
      await page.evaluate(() => {
        const engine = window.gemEngine;
        const update = engine.update.bind(engine);
        const change = engine.changeActivity.bind(engine);
        let roll = 0;
        Math.random = () => (roll = (roll + 0.6180339887498949) % 1);
        engine.update = (canvas, props) => update(canvas, { ...props, routine: null });
        window.__handsWhenToolCame = {};
        engine.changeActivity = (gem, activity, now) => {
          if (gem.play?.r.hands) window.__handsWhenToolCame[activity] = (window.__handsWhenToolCame[activity] ?? 0) + 1;
          return change(gem, activity, now);
        };
        for (const gem of engine.avatars) engine.update(gem.canvas, gem.props);
      });
      for (const activity of CHANGES) {
        await page.getByRole("button", { name: new RegExp(`^${activity}$`, "i") }).click();
        await drawn(page, 90);
      }
      const busy = await page.evaluate(() => window.__handsWhenToolCame);
      for (const tool of TOOLS) if (!busy[tool]) failures.push(`transitions: no gem's routine drew hands when ${tool} began`);
      console.log(`transitions: gems with a routine's hands out when a tool came: ${TOOLS.map((tool) => `${tool} ${busy[tool] ?? 0}`).join(", ")}`);
    }
    for (const [width, height] of name === "transitions" ? [] : SIZES) {
      await page.setViewportSize({ width, height });
      for (const theme of ["dark", "light"]) {
        if (theme === "light") await light.click();
        await page.waitForFunction((dark) => !!document.querySelector(".dark") === dark, theme === "dark");
        await drawn(page, 2);
        await wakeAll(page, 2, played);
        if (played && name.startsWith("routines-")) {
          const ids = await page.locator("[data-routine]").evaluateAll((tiles) => tiles.map((tile) => tile.dataset.routine));
          const missed = ids.filter((id) => !played.has(`${name.slice("routines-".length)}/${id}`));
          if (missed.length || !ids.length) failures.push(`${name}: not drawn to the end: ${missed.join(", ") || "no routine at all"}`);
          const [longest, seconds] = [...played].sort((a, b) => b[1] - a[1])[0];
          console.log(`${name}: ${ids.length} routines drawn to the end, the longest ${longest} for ${seconds.toFixed(1)} s`);
        }
        played = null;
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        if (overflow > 0) failures.push(`${name} ${width} ${theme}: page is ${overflow}px wider than the window`);
        await page.screenshot({ path: path.join(out, `${name}-${width}-${theme}.png`), fullPage: true, animations: "disabled" });
        shots += 1;
        if (theme === "light") await light.click();
      }
    }
    const hands = await page.evaluate(() => window.__handsMax());
    if (hands > 2) failures.push(`${name}: a gem drew ${hands} hands in one frame`);
    failures.push(...errors.map((e) => `${name}: ${e}`));
    console.log(`${name}: max hands per gem per frame ${hands}, errors ${errors.length}`);
    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}
assert.deepEqual(failures, [], failures.join("\n"));
console.log(`PASS: ${scenarios.length} scenarios, ${shots} screenshots in ${out}`);
