// Run after `npm run build`: node tests/voice-room-2096-browser-proof.mjs <output folder>
// Exercises the production room controller and bar through six healthy SSE drops.
import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const testRoot = path.dirname(fileURLToPath(import.meta.url));
const outputRoot = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "voice-room-2096-proof"));
const proofRoot = path.join(outputRoot, "ui-proof");
const screenshotPath = path.join(proofRoot, "voice-room-2096-listening-after-six-drops.png");
const cacheRoot = await mkdtemp(path.join(os.tmpdir(), "voice-room-2096-vite-"));
const livekitStub = path.join(testRoot, "voice-room-2096-livekit-stub.ts");
const stubPlugin = {
  name: "voice-room-2096-livekit-stub",
  enforce: "pre",
  resolveId(source, importer) {
    const resolvedImporter = importer?.split("?")[0] ?? "";
    if (source === "./livekit-room" && resolvedImporter.endsWith("/src/voice/voice-room.tsx")) {
      return livekitStub;
    }
    return null;
  },
};

await mkdir(proofRoot, { recursive: true });
let server;
let browser;
try {
  server = await createServer({
    configFile: path.join(frontendRoot, "vite.config.ts"),
    configLoader: "runner",
    root: frontendRoot,
    cacheDir: path.join(cacheRoot, "cache"),
    logLevel: "error",
    clearScreen: false,
    optimizeDeps: { entries: ["tests/voice-room-2096-browser-fixture.ts"] },
    plugins: [stubPlugin],
    server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
  });
  await server.listen();
  const address = server.httpServer?.address();
  if (!address || typeof address === "string") throw new Error("Vite did not expose its local listener address.");

  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const page = await browser.newPage({ viewport: { width: 960, height: 420 }, deviceScaleFactor: 1 });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.addInitScript(() => {
    window.__voiceRoom2096Proof = {
      streamCalls: 0,
      streamDrops: 0,
      roomConnected: false,
      microphoneEnabled: false,
    };
  });
  await page.route("**/voice-room-2096-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Voice room proof</title></head><body><div id="root"></div><script type="module" src="/tests/voice-room-2096-browser-fixture.ts"></script></body></html>',
  }));
  await page.goto(`http://127.0.0.1:${address.port}/voice-room-2096-proof.html`, { waitUntil: "commit" });
  await page.getByRole("button", { name: "Start voice" }).waitFor({ timeout: 90_000 });
  await page.getByRole("button", { name: "Start voice" }).click();
  await page.waitForFunction(() => {
    const state = document.querySelector('[data-slot="aui_voice-room-state"]')?.textContent?.trim();
    return window.__voiceRoom2096Proof.streamCalls >= 7 || state === "Disconnected";
  }, undefined, { timeout: 15_000 });

  const state = page.locator('[data-slot="aui_voice-room-state"]');
  assert.equal(await state.textContent(), "Listening", "the real room bar stays active after six SSE drops");
  const proof = await page.evaluate(() => window.__voiceRoom2096Proof);
  assert.deepEqual(proof, {
    streamCalls: 7,
    streamDrops: 6,
    roomConnected: true,
    microphoneEnabled: true,
  });
  assert.deepEqual(pageErrors, [], "the voice room proof renders without browser errors");

  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  console.log("voice-room-2096 browser proof: PASS; six healthy SSE drops; Listening screenshot saved under ui-proof/");
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheRoot, { recursive: true, force: true });
}
