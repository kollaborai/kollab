// Run after `npm ci`: npm run test:e2e:gem-crown [-- <screenshot folder>]
// #2632: an installed gem hat (the Hamburger Hat example) is drawn on bare, hairy, furry and pointed gems,
// idle and at work, and a gem without a hat draws none of it.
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
  const page = await browser.newPage({ viewport: { width: 860, height: 900 }, deviceScaleFactor: 1, reducedMotion: "reduce" });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
  await page.goto(`${origin}/tests/acceptance/gem-crown-2632.html`);
  await page.waitForFunction(() => document.documentElement.dataset.gemCrownFixture === "ready", null, { timeout: 60_000 });

  // The bun's color (#E6A75B) in the top half of each gem's canvas: the hat is there and sits above the face.
  const bun = () => [...document.querySelectorAll("[data-tile]")].map((tile) => {
    const canvas = tile.querySelector("canvas");
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, Math.round(canvas.height / 2)).data;
    let count = 0;
    for (let i = 0; i < data.length; i += 4) {
      if (Math.abs(data[i] - 230) < 14 && Math.abs(data[i + 1] - 167) < 14 && Math.abs(data[i + 2] - 91) < 14 && data[i + 3] > 200) count += 1;
    }
    return { id: tile.dataset.tile, installed: tile.dataset.installed === "true", count };
  });
  let counts = [];
  await page.waitForFunction((check) => new Function(`return (${check})()`)().filter((t) => t.installed).every((t) => t.count > 40), bun.toString(), { timeout: 30_000 })
    .catch(() => undefined);
  counts = await page.evaluate(bun);
  for (const tile of counts.filter((t) => t.installed)) assert.ok(tile.count > 40, `${tile.id}: the Hamburger Hat is not drawn (${tile.count} bun pixels)`);
  for (const tile of counts.filter((t) => t.id.endsWith("-none"))) assert.ok(tile.count < 5, `${tile.id}: a gem without a hat drew hat colors`);
  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "gem-crown-2632.png"), fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log(`PASS: the Hamburger Hat is drawn on ${counts.filter((t) => t.installed).length} gems (bare, hair, fur, pointed; idle and working).`);
} finally {
  await browser?.close();
  await vite.close();
}
