// Run after the frontend build: node tests/metaball-loader-1941-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const output = path.resolve(process.argv[2] ?? "dist/metaball-loader-1941-proof");
await fs.mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 720, height: 480 } });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.goto(`${baseUrl}/tests/metaball-loader-1941.html`);
  await page.getByRole("heading", { name: "Loading your workspace" }).waitFor();
  const large = page.locator('[aria-label="Loading workspace"]');
  const small = page.locator('[aria-label="Loading files"]');
  await large.locator("canvas").waitFor();
  assert.equal(await small.locator("canvas").count(), 1, "16 px loader renders to canvas");
  assert.equal(await small.locator("svg").count(), 0, "16 px loader renders the morphing goo");
  const firstSmallFrame = await small.locator("canvas").evaluate((canvas) => {
    const ctx = canvas.getContext("2d");
    return Array.from(ctx.getImageData(0, 0, canvas.width, canvas.height).data);
  });
  await page.waitForTimeout(400);
  const secondSmallFrame = await small.locator("canvas").evaluate((canvas) => {
    const ctx = canvas.getContext("2d");
    return Array.from(ctx.getImageData(0, 0, canvas.width, canvas.height).data);
  });
  assert.notDeepEqual(secondSmallFrame, firstSmallFrame, "16 px loader changes pixels over two frames");
  assert.equal(await large.evaluate((element) => getComputedStyle(element).flexShrink), "0");
  await page.screenshot({ path: path.join(output, "metaball-loader-1941.png"), fullPage: true });
  await page.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await small.locator("canvas").count(), 1, "reduced motion keeps the canvas renderer");
  assert.equal(await small.locator("svg").count(), 0, "reduced motion does not switch to SVG");
  await large.locator("canvas").evaluate((canvas) => {
    canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
  });
  await large.locator("svg").waitFor();
  assert.equal(await large.locator("canvas").count(), 0, "a lost context falls back to SVG");
  assert.deepEqual(pageErrors, [], "the loading screen has no browser errors");
  const noWebglPage = await browser.newPage();
  await noWebglPage.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      if (type === "webgl" || type === "webgl2") return null;
      return getContext.call(this, type, ...args);
    };
  });
  await noWebglPage.goto(`${baseUrl}/tests/metaball-loader-1941.html`);
  const noWebglLarge = noWebglPage.locator('[aria-label="Loading workspace"]');
  await noWebglLarge.locator("svg").waitFor();
  assert.equal(await noWebglLarge.locator("canvas").count(), 0, "unavailable WebGL falls back to SVG");
  await noWebglPage.close();
  console.log("PASS: both sizes render, reduced motion is honored, WebGL failures fall back; screenshot metaball-loader-1941.png");
} finally {
  if (browser) await browser.close();
  await server.close();
}
