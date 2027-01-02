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
// Every tool comes out while every routine of these activities plays, and goes away into the activity again.
const TOOLS = ["tasking", "messaging", "searching"];
const PLAYING = ["idle", "thinking", "typing", "reading", "speaking", "dance", "waiting", "error"];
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
// gem-props.ts handAt(), and every other one that the frame filled in the same paint, before it or
// after it. The engine clears a gem's whole 2D canvas before each frame, so one clear closes one
// frame's count, and also counts the frame for the waits below.
const HAND_PROBE = `(() => {
  const P = CanvasRenderingContext2D.prototype, ratio = 0.042 / 0.027, stats = new Map(), frames = new Map();
  window.__frameCount = (c) => frames.get(c) ?? 0;
  window.__inView = (c) => { const r = c.getBoundingClientRect(); return r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; };
  const oB = P.beginPath, oE = P.ellipse, oF = P.fill, oC = P.clearRect;
  const flush = (s) => { let n = 0; for (const [ellipses, hand] of s.paints.values()) if (hand) n += ellipses; s.max = Math.max(s.max, n); s.paints.clear(); };
  window.__handsMax = () => { let m = 0; for (const s of stats.values()) { flush(s); m = Math.max(m, s.max); } return m; };
  P.beginPath = function (...a) { this.__shapes = []; return oB.apply(this, a); };
  P.ellipse = function (x, y, rx, ry, ...a) { this.__shapes?.push(ry > 0 && rx > 0.3 && Math.abs(rx / ry - ratio) < 1e-6); return oE.call(this, x, y, rx, ry, ...a); };
  P.fill = function (...a) {
    if (this.__shapes?.length) {
      let s = stats.get(this.canvas);
      if (!s) stats.set(this.canvas, (s = { max: 0, paints: new Map() }));
      const [ellipses, hand] = s.paints.get(this.fillStyle) ?? [0, false];
      s.paints.set(this.fillStyle, [ellipses + this.__shapes.length, hand || this.__shapes.includes(true)]);
    }
    return oF.apply(this, a);
  };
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

// Writes down, frame by frame as the engine draws them, which routines were on screen from their start to their end, each
// with the second of its last frame that was drawn. One that is cut short does not count, nor one of which a quarter of a
// second or more was never drawn: a page that stood still, or a gem that was not on screen. A celebration has no end of
// its own, it ends when the next starts.
function watchRoutines() {
  const engine = window.gemEngine;
  const paint = engine.paint2d.bind(engine);
  const playing = new Map();
  window.__whole = new Map();
  const ended = (gem, on, end) => {
    if (Math.max(on.undrawn, end - on.at) < 0.25) window.__whole.set(gem, [on.id, on.at]);
  };
  engine.paint2d = (frame, atlas) => {
    paint(frame, atlas);
    const gem = frame.avatar;
    if (!gem.play) return;
    const { since, until } = gem.routine;
    const { r, c, mode } = gem.play;
    let on = playing.get(gem);
    if (on?.since !== since) {
      if (on && (on.until === Infinity || since >= on.until)) ended(gem, on, Math.min(on.until, since) - on.since);
      playing.set(gem, (on = { id: `${mode}/${r.id}`, since, until, at: 0, undrawn: 0 }));
    }
    on.undrawn = Math.max(on.undrawn, c.u - on.at);
    on.at = c.u;
    if (c.u >= until - since) ended(gem, on, until - since); // the lab's own tiles go on with their one routine
  };
}

// Resolves once every gem on screen drew a whole routine, and returns those routines with their seconds.
async function playedThrough(page) {
  await page.waitForFunction(
    () => {
      const onScreen = [...window.gemEngine.avatars].filter((a) => a.play && window.__inView(a.canvas));
      window.__played = onScreen.map((a) => window.__whole.get(a));
      return window.__played.every(Boolean);
    },
    undefined,
    { timeout: 600_000 },
  );
  return page.evaluate(() => window.__played);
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
  // The probe itself: it counts every hand of a path, also one with other proportions in a hand's paint, and nothing else.
  const blank = await browser.newPage();
  await blank.evaluate(HAND_PROBE);
  const five = await blank.evaluate(() => {
    const ctx = document.createElement("canvas").getContext("2d");
    for (const [paint, ...widths] of [["#abc", 3.6], ["#abc", 4.2, 4.2, 4.3], ["#123", 4.3], ["#abc", 3.6]]) {
      ctx.fillStyle = paint;
      ctx.beginPath();
      for (const rx of widths) ctx.ellipse(10, 10, rx, 2.7, 0, 0, 7);
      ctx.fill();
    }
    return window.__handsMax();
  });
  assert.equal(five, 5, `the probe counts ${five} of 5 hands`);
  await blank.close();
  for (const [name, query] of scenarios) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    await context.addInitScript(HAND_PROBE);
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(`pageerror ${String(e).slice(0, 200)}`));
    page.on("console", (m) => m.type() === "error" && !m.location().url?.endsWith("/@vite/client") && errors.push(`console.error ${m.text().slice(0, 200)}`));
    page.on("response", (r) => r.status() >= 400 && errors.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`));
    await page.goto(`${base}?${query}`, { waitUntil: "load" });
    await page.waitForFunction(() => document.querySelectorAll("canvas").length > 0 && window.gemEngine);
    await page.evaluate(watchRoutines);
    let played = new Map(); // the first pass draws every routine to its end for the hand count; later passes only wake the gems
    const light = page.getByRole("button", { name: "Light", exact: true });
    if (name === "transitions") {
      await page.waitForFunction(() => [...window.gemEngine.avatars].some((a) => a.play));
      // Pinned, the gems on screen play the first, the second, the third routine of the activity and so on, which starts
      // over after the last. The pins end when a tool comes out: a pin overrides the engine's own rule that a gem with a
      // tool in hand plays no routine with hands, and the app has no pins.
      await page.evaluate(() => {
        const engine = window.gemEngine;
        const update = engine.update.bind(engine);
        const change = engine.changeActivity.bind(engine);
        const pins = new Map([...engine.avatars].filter((a) => window.__inView(a.canvas)).map((a, i) => [a.canvas, i]));
        let pinned = false;
        engine.update = (canvas, props) => update(canvas, { ...props, routine: pinned ? (pins.get(canvas) ?? null) : null });
        window.__pin = (on) => {
          pinned = on;
          if (on) for (const a of engine.avatars) engine.update(a.canvas, a.props);
        };
        window.__withHandsWhenItCame = {};
        engine.changeActivity = (gem, activity, now) => {
          if (gem.play?.r.hands) (window.__withHandsWhenItCame[activity] ??= []).push(`${gem.play.mode}/${gem.play.r.id}`);
          return change(gem, activity, now);
        };
      });
      const press = async (activity) => {
        await page.getByRole("button", { name: new RegExp(`^${activity}$`, "i") }).click();
        await drawn(page, 90); // long enough for the laptop to finish sliding and the tool to be put away
      };
      for (const activity of PLAYING) {
        for (const tool of TOOLS) {
          await page.evaluate(() => window.__pin(true));
          await press(activity);
          await page.evaluate(() => window.__pin(false));
          await press(tool);
          await press(activity);
        }
      }
      // Every routine with hands that the app has, not only those that a gem here happened to play.
      const withHands = await page.evaluate(() => window.gemRoutines.filter((r) => r.hands).map((r) => r.id));
      const came = await page.evaluate(() => window.__withHandsWhenItCame);
      const before = failures.length;
      for (const tool of TOOLS) {
        const missed = withHands.filter((id) => !came[tool]?.includes(id));
        if (missed.length || !withHands.length) failures.push(`transitions: ${tool} never came while these drew hands: ${missed.join(", ") || "no routine at all"}`);
      }
      if (failures.length === before) console.log(`transitions: ${TOOLS.join(", ")} each came while each of the ${withHands.length} routines with hands played`);
    }
    for (const [width, height] of name === "transitions" ? [] : SIZES) {
      await page.setViewportSize({ width, height });
      for (const theme of ["dark", "light"]) {
        if (theme === "light") await light.click();
        await page.waitForFunction((dark) => !!document.querySelector(".dark") === dark, theme === "dark");
        await drawn(page, 2);
        await wakeAll(page, 2, played);
        if (played && name.startsWith("routines-")) {
          // A frame at or after the end that each routine's own definition asks for, not the end that the engine set.
          const all = await page.evaluate((mode) => window.gemRoutines.filter((r) => r.id.startsWith(`${mode}/`)), name.slice("routines-".length));
          const missed = all.filter((r) => !(played.get(r.id) >= r.least)).map((r) => `${r.id} (${(played.get(r.id) ?? 0).toFixed(1)} of ${r.least} s)`);
          if (missed.length || !all.length) failures.push(`${name}: not drawn to the end: ${missed.join(", ") || "no routine at all"}`);
          const [longest, seconds] = [...played].sort((a, b) => b[1] - a[1])[0];
          console.log(`${name}: ${all.length - missed.length} of ${all.length} routines drawn to the end, the longest ${longest} for ${seconds.toFixed(1)} s`);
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
