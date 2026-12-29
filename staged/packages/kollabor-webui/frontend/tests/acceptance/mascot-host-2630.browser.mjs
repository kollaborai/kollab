// Run after `npm ci`: npm run test:e2e:mascot-host [-- <screenshot folder>]
// #2630: the mascot host draws the reference characters, fits a skinned part to its character, and draws at the
// screen's pixel density. Runs at deviceScaleFactor 2 so a canvas drawn at CSS size shows up as a failure.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const repoRoot = path.resolve(root, "../../..");
const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const vite = await createServer({ root, configFile: path.join(root, "vite.config.ts"), logLevel: "error",
  server: { host: "127.0.0.1", port: 0, fs: { allow: [repoRoot] } } });
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  // CI runners have no GPU: SwiftShader gives every machine the same software WebGL.
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const open = async (fixture) => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 2 });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/*", (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
    await page.goto(`${origin}/tests/acceptance/${fixture}.html`);
    return { page, errors };
  };

  const host = await open("mascot-host-2630");
  await host.page.waitForFunction(() => document.documentElement.dataset.mascotFixture === "ready", null, { timeout: 60_000 });
  const canvases = await host.page.evaluate(() => [...document.querySelectorAll("canvas")].map((canvas) => {
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    let painted = 0;
    for (let i = 3; i < data.length; i += 4) if (data[i] > 0) painted += 1;
    return { id: canvas.id, width: canvas.width, cssWidth: canvas.clientWidth, painted };
  }));
  for (const canvas of canvases) {
    assert.ok(canvas.painted > 0, `${canvas.id} drew nothing`);
    assert.equal(canvas.width, canvas.cssWidth * 2, `${canvas.id} is drawn at CSS size on a 2x screen`);
  }
  // Stills borrow render slots too, so the injected backend may wait its turn for one.
  await host.page.waitForFunction(() => document.documentElement.dataset.mascotInjectedBackend === "rendered", null, { timeout: 20_000 })
    .catch(() => assert.fail("the injected renderer never drew"));
  // A still (reduced motion here, every sidebar row in the app) wears its parts: the poster alone has no cap.
  const capped = (selector) => {
    const canvas = document.querySelector(selector);
    const top = canvas.getContext("2d").getImageData(0, 0, canvas.width, Math.round(canvas.height * 0.35)).data;
    let cap = 0;
    for (let i = 0; i < top.length; i += 4) if (top[i] > 170 && top[i + 1] > 125 && top[i + 1] < 200 && top[i + 2] < 100 && top[i + 3] > 200) cap += 1;
    return cap > 300;
  };
  await host.page.waitForFunction(capped, "#still", { timeout: 20_000 }).catch(() => assert.fail("the reduced-motion still shows the poster without its Flat Cap"));
  await host.page.waitForFunction(capped, "#hat-later", { timeout: 20_000 }).catch(() => assert.fail("a still given a hat after it drew keeps showing no hat"));
  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await host.page.screenshot({ path: path.join(outputDir, "mascot-host-2630.png") });
  }
  assert.deepEqual(host.errors, []);
  await host.page.close();

  assert.equal(browser.contexts().flatMap((context) => context.pages()).length, 0, "no page remains open before the skinned fixture");
  const skinned = await open("mascot-skinned-2630");
  await skinned.page.waitForFunction(() => typeof window.__skinnedFixtureRun === "function", null, { timeout: 60_000 });
  const stats = await skinned.page.evaluate(() => window.__skinnedFixtureRun());
  assert.equal(stats.mismatchInitial.count, 0, "a part made for another character is not drawn");
  assert.deepEqual(skinned.errors, []);
  console.log(`PASS: ${canvases.length} host canvases drawn at 2x; skinned part follows its clip and the misfit stays hidden.`);
} finally {
  await browser?.close();
  await vite.close();
}
