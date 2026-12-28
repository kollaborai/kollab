// Run after `npm run build`: node tests/voiceprint-recording-3165-browser-proof.mjs <output folder>
// Captures the production PanelHost at 12 and 24 seconds; the fixture holds each state for capture.
// Switch: optional output folder; defaults to a temporary voiceprint-recording-3165-proof directory.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import { launchAcceptanceBrowser } from "./learn-browser-acceptance.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputRoot = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "voiceprint-recording-3165-proof"));
const proofRoot = path.join(outputRoot, "ui-proof");
const viteCacheRoot = await mkdtemp(path.join(os.tmpdir(), "voiceprint-recording-3165-vite-"));
const screenshots = [
  path.join(proofRoot, "voiceprint-recording-3165-12-of-30.png"),
  path.join(proofRoot, "voiceprint-recording-3165-24-of-30.png"),
];
let server;
let browser;

await mkdir(proofRoot, { recursive: true });
try {
  server = await createServer({
    configFile: path.join(frontendRoot, "vite.config.ts"),
    configLoader: "runner",
    root: frontendRoot,
    logLevel: "error",
    clearScreen: false,
    cacheDir: path.join(viteCacheRoot, "cache"),
    optimizeDeps: { entries: ["tests/voiceprint-recording-3165-browser-fixture.tsx"] },
    server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
  });
  await server.listen();
  const address = server.httpServer?.address();
  if (!address || typeof address === "string") throw new Error("Vite did not expose its local listener address.");
  const baseUrl = `http://127.0.0.1:${address.port}`;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.addInitScript(() => {
    window.__voiceprint3165Proof = { calls: [], progressSeconds: [], advanceTo24: false };
  });
  await page.route("**/voiceprint-recording-3165-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><meta charset="UTF-8"><title>Voiceprint recording proof</title></head><body><div id="root"></div><script type="module" src="/tests/voiceprint-recording-3165-browser-fixture.tsx"></script></body></html>',
  }));
  await page.goto(`${baseUrl}/voiceprint-recording-3165-proof.html`, { waitUntil: "commit" });

  await page.getByRole("button", { name: "Record Voiceprint", exact: true }).waitFor({ timeout: 90_000 });
  await page.getByRole("button", { name: "Record Voiceprint", exact: true }).click();
  await page.getByText("Recording: 12 of 30 seconds", { exact: true }).waitFor({ timeout: 10_000 });
  const passage = page.getByText(
    "On quiet mornings I make coffee, open the window and listen to the birds. Then I check my notes, fix whatever broke overnight and plan the day. My favorite lunch is a warm bowl of soup with fresh bread. In the evening we walk the dog past the park, talk about the weather, and watch the sky turn orange, purple and gray before it gets dark. On weekends I drive to the lake with a thermos of tea and a good book. The water is cold, but the view is worth the trip, and nobody asks me for anything until the sun goes down. I always bring a jacket, because the wind picks up around five.",
    { exact: true },
  );
  await passage.waitFor();
  assert.equal(await page.getByRole("progressbar").getAttribute("aria-valuenow"), "40");
  await page.screenshot({ path: screenshots[0], fullPage: true, animations: "disabled" });

  await page.evaluate(() => { window.__voiceprint3165Proof.advanceTo24 = true; });
  await page.getByText("Recording: 24 of 30 seconds", { exact: true }).waitFor({ timeout: 5_000 });
  assert.equal(await page.getByRole("progressbar").getAttribute("aria-valuenow"), "80");
  await page.screenshot({ path: screenshots[1], fullPage: true, animations: "disabled" });
  const proof = await page.evaluate(() => window.__voiceprint3165Proof);
  assert.equal(proof.calls[0], "record_voiceprint");
  assert.ok(proof.calls.slice(1).length > 0 && proof.calls.slice(1).every((action) => action === "voiceprint_progress"));
  assert.ok(proof.progressSeconds.includes(12) && proof.progressSeconds.includes(24));
  assert.deepEqual(pageErrors, [], "the voiceprint recording screen renders without browser errors");
  console.log("voiceprint-recording-3165 browser proof: PASS; passage shown at 12/30 and 24/30 seconds; two screenshots saved.");
} finally {
  await browser?.close();
  await server?.close();
  await rm(viteCacheRoot, { recursive: true, force: true });
}
