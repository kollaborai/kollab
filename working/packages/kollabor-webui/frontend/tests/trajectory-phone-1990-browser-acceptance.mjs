import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "trajectory-phone-1990-proof"));
const screenshotPath = path.join(outputDir, "trajectory-record-detail-phone.png");
await mkdir(outputDir, { recursive: true });
const cacheRoot = await mkdtemp(path.join(os.tmpdir(), "trajectory-phone-1990-vite-"));
let server;
let browser;
try {
  const vite = await openVite({
    cacheDir: path.join(cacheRoot, "cache"),
    configLoader: "runner",
    optimizeDeps: { entries: ["tests/trajectory-phone-1990-browser-fixture.tsx"] },
  });
  server = vite.server;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  page.on("pageerror", (error) => console.error(`browser page error: ${error.message}`));
  page.on("console", (message) => { if (message.type() === "error") console.error(`browser console error: ${message.text()}`); });
  await page.route("**/trajectory-phone-1990-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Trajectory phone proof</title></head><body><div id="root"></div><script type="module" src="/tests/trajectory-phone-1990-browser-fixture.tsx"></script></body></html>',
  }));
  await page.goto(`${vite.baseUrl}/trajectory-phone-1990-proof.html`, { waitUntil: "commit" });
  await page.getByTestId("trajectory-view").waitFor({ state: "attached", timeout: 90_000 });
  const row = page.locator("[data-record-id]");
  await row.click();
  const detail = page.getByTestId("trajectory-record-detail");
  await detail.waitFor();
  const widths = await detail.locator("pre").evaluate((detailElement) => {
    return {
      viewport: document.documentElement.clientWidth,
      page: document.documentElement.scrollWidth,
      detail: detailElement.clientWidth,
      detailContent: detailElement.scrollWidth,
    };
  });
  console.log(`phone widths: ${JSON.stringify(widths)}`);
  assert.ok(widths.detail > 0, "record detail must be visible");
  assert.ok(widths.detail <= widths.viewport, `record detail must fit phone width: ${JSON.stringify(widths)}`);
  assert.ok(widths.page <= widths.viewport, `page must fit phone width: ${JSON.stringify(widths)}`);
  assert.ok(widths.detailContent <= widths.detail, `record text must wrap without horizontal scrolling: ${JSON.stringify(widths)}`);
  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  console.log(`trajectory phone browser proof: PASS; screenshot ${screenshotPath}`);
} finally {
  if (browser) await browser.close();
  if (server) await server.close();
  await rm(cacheRoot, { recursive: true, force: true });
}
