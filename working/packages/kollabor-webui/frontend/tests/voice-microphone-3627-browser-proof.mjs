// Run after `npm run build`: node tests/voice-microphone-3627-browser-proof.mjs <output folder>
// Stages the production microphone buttons in a composer fixture without a voice engine or microphone.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer as createHttpServer } from "node:http";
import react from "@vitejs/plugin-react";
import { chromium } from "playwright-core";
import { build as viteBuild } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixturePath = "/voice-microphone-3627-proof.html";
const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-voice-microphone-3627-proof"));
const cacheDir = await mkdtemp(path.join(os.tmpdir(), "kollab-voice-microphone-3627-proof-"));
const bundleRoot = path.join(cacheDir, "bundle");
const bundlePath = path.join(bundleRoot, "voice-microphone-3627-proof.js");
const sizes = [
  { width: 1280, height: 900, touch: false },
  { width: 820, height: 1100, touch: false },
  { width: 390, height: 844, touch: true },
];
const themes = ["dark", "light"];
const screenshots = [];
const browserExecutablePath = process.env.CHROME_PATH ?? (process.platform === "linux"
  ? ["/opt/google/chrome/chrome", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(existsSync)
  : undefined);
const builtIndex = await readFile(path.join(frontendRoot, "dist/index.html"), "utf8");
const styleAsset = builtIndex.match(/href="\.\/(assets\/[^" ]+\.css)"/)?.[1];
if (!styleAsset) throw new Error("The production stylesheet is missing; run npm run build before this proof.");

await mkdir(outputDir, { recursive: true });
let httpServer;
let browser;
try {
  console.log("voice microphone 3627 browser proof: bundling focused fixture");
  await viteBuild({
    configFile: false,
    root: frontendRoot,
    logLevel: "error",
    plugins: [react()],
    resolve: {
      alias: {
        "@": path.join(frontendRoot, "src"),
        "@aliimam/icons": path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs"),
      },
    },
    define: { __KOLLAB_STORE_BUILD__: "false" },
    build: {
      outDir: bundleRoot,
      emptyOutDir: true,
      rollupOptions: {
        input: path.join(frontendRoot, "tests/voice-microphone-3627-browser-fixture.tsx"),
        output: { entryFileNames: "voice-microphone-3627-proof.js" },
      },
    },
  });
  const distRoot = path.resolve(frontendRoot, "dist");
  const contentType = (file) => ({
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
  })[path.extname(file)] ?? "application/octet-stream";
  const sendFile = async (response, file) => {
    try {
      const body = await readFile(file);
      response.writeHead(200, { "Content-Type": contentType(file) });
      response.end(body);
    } catch {
      response.writeHead(404);
      response.end();
    }
  };
  httpServer = createHttpServer(async (request, response) => {
    const pathname = new URL(request.url ?? "/", "http://127.0.0.1").pathname;
    if (pathname === fixturePath) {
      response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      response.end(`<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="stylesheet" crossorigin href="/dist/${styleAsset}"><title>Voice microphone proof</title></head><body><div id="root"></div><script type="module" src="/voice-microphone-3627-proof.js"></script></body></html>`);
      return;
    }
    if (pathname === "/voice-microphone-3627-proof.js") {
      await sendFile(response, bundlePath);
      return;
    }
    if (pathname.startsWith("/dist/")) {
      const file = path.resolve(distRoot, decodeURIComponent(pathname.slice("/dist/".length)));
      if (file === distRoot || !file.startsWith(`${distRoot}${path.sep}`)) {
        response.writeHead(404);
        response.end();
        return;
      }
      await sendFile(response, file);
      return;
    }
    response.writeHead(404);
    response.end();
  });
  await new Promise((resolve, reject) => {
    httpServer.once("error", reject);
    httpServer.listen(0, "127.0.0.1", resolve);
  });
  const address = httpServer.address();
  if (!address || typeof address === "string") throw new Error("The proof server did not expose its local listener address.");
  console.log("voice microphone 3627 browser proof: fixture ready");

  console.log("voice microphone 3627 browser proof: launching browser");
  browser = await chromium.launch({
    headless: true,
    timeout: 30_000,
    ...(browserExecutablePath ? { executablePath: browserExecutablePath } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  console.log("voice microphone 3627 browser proof: browser started");

  for (const group of [sizes.filter((size) => !size.touch), sizes.filter((size) => size.touch)]) {
    const firstSize = group[0];
    const context = await browser.newContext({
      viewport: { width: firstSize.width, height: firstSize.height },
      deviceScaleFactor: 1,
      reducedMotion: "reduce",
      isMobile: firstSize.touch,
      hasTouch: firstSize.touch,
    });
    try {
      const page = await context.newPage();
      const pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.goto(`http://127.0.0.1:${address.port}${fixturePath}`, { waitUntil: "commit" });
      const button = (name) => page.getByRole("button", { name, exact: true });
      await button("Talk").waitFor({ timeout: 60_000 });
      console.log(`voice microphone 3627 browser proof: fixture ready; touch=${firstSize.touch}`);
      const measure = () => page.evaluate(() => {
        const row = document.querySelector(".aui-composer-row");
        const shell = document.querySelector('[data-slot="aui_composer-shell"]');
        const mic = document.querySelector('.aui-composer-slot button[aria-label="Talk"], .aui-composer-slot button[aria-label="Mute"], .aui-composer-slot button[aria-label="Unmute"], .aui-composer-slot button[aria-label="Voice is starting"]');
        if (!(row instanceof HTMLElement) || !(shell instanceof HTMLElement) || !(mic instanceof HTMLElement)) {
          throw new Error("The composer or microphone button is missing.");
        }
        const bounds = (element) => {
          const { left, right, width, height } = element.getBoundingClientRect();
          return { left, right, width, height };
        };
        return {
          row: bounds(row),
          shell: bounds(shell),
          mic: bounds(mic),
          pageWidth: document.documentElement.scrollWidth,
          viewportWidth: innerWidth,
          notice: document.querySelector('[data-slot="aui_voice-notice"]')?.textContent ?? null,
        };
      });

      for (const size of group) {
        await page.setViewportSize({ width: size.width, height: size.height });
        for (const theme of themes) {
          await page.evaluate((activeTheme) => document.documentElement.classList.toggle("dark", activeTheme === "dark"), theme);
          await page.evaluate(() => window.__voiceMicrophone3627Proof?.setLook("off"));
          await button("Talk").waitFor();
          const off = await measure();
          assert.deepEqual(await page.locator(".aui-composer-slot button").evaluateAll((buttons) => buttons.map((item) => item.getAttribute("aria-label"))), ["Talk"], `${size.width} px ${theme}: off controls`);
          assert.equal(off.pageWidth, off.viewportWidth, `${size.width} px ${theme}: no sideways overflow while off`);
          assert.equal(off.notice, null, `${size.width} px ${theme}: no status strip while off`);
          await page.screenshot({ path: path.join(outputDir, `voice-microphone-3627-off-${size.width}${theme === "light" ? "-light" : ""}.png`), animations: "disabled" });
          screenshots.push(`off-${size.width}${theme === "light" ? "-light" : ""}`);

          await button("Talk").click();
          await button("Voice is starting").waitFor();
          assert.equal(await page.locator(".voice-ring").count(), 1, `${size.width} px ${theme}: starting ring is visible`);
          const starting = await measure();
          assert.deepEqual(await page.locator(".aui-composer-slot button").evaluateAll((buttons) => buttons.map((item) => item.getAttribute("aria-label"))), ["Turn voice off", "Voice is starting"], `${size.width} px ${theme}: starting controls`);
          assert.equal(starting.shell.height, off.shell.height, `${size.width} px ${theme}: the composer does not grow while starting`);
          assert.equal(starting.pageWidth, starting.viewportWidth, `${size.width} px ${theme}: no sideways overflow while starting`);
          assert.ok(Math.abs(starting.mic.left - off.mic.left) <= 0.5, `${size.width} px ${theme}: the microphone stays in place while starting`);
          await page.screenshot({ path: path.join(outputDir, `voice-microphone-3627-starting-${size.width}${theme === "light" ? "-light" : ""}.png`), animations: "disabled" });
          screenshots.push(`starting-${size.width}${theme === "light" ? "-light" : ""}`);

          await page.evaluate(() => window.__voiceMicrophone3627Proof?.setLook("on"));
          await button("Mute").waitFor();
          assert.equal(await page.locator('.voice-glow[data-talking="true"]').count(), 1, `${size.width} px ${theme}: listening glow follows speech`);
          assert.equal(await page.getByRole("status").textContent(), "Kollab hears you.", `${size.width} px ${theme}: listening status`);
          const listening = await measure();
          assert.equal(listening.shell.height, off.shell.height, `${size.width} px ${theme}: the composer does not grow while listening`);
          assert.ok(Math.abs(listening.mic.left - off.mic.left) <= 0.5, `${size.width} px ${theme}: the microphone stays in place while listening`);
          await page.screenshot({ path: path.join(outputDir, `voice-microphone-3627-listening-${size.width}${theme === "light" ? "-light" : ""}.png`), animations: "disabled" });
          screenshots.push(`listening-${size.width}${theme === "light" ? "-light" : ""}`);

          await button("Mute").click();
          await button("Unmute").waitFor();
          assert.equal(await page.getByRole("status").textContent(), "The microphone is muted.", `${size.width} px ${theme}: muted status`);
          const muted = await measure();
          assert.equal(muted.shell.height, off.shell.height, `${size.width} px ${theme}: the composer does not grow while muted`);
          assert.ok(Math.abs(muted.mic.left - off.mic.left) <= 0.5, `${size.width} px ${theme}: the microphone stays in place while muted`);
          if (size.touch) {
            assert.ok(muted.mic.width >= 44 && muted.mic.height >= 44, `${size.width} px ${theme}: microphone meets the touch target`);
          }
          await page.screenshot({ path: path.join(outputDir, `voice-microphone-3627-muted-${size.width}${theme === "light" ? "-light" : ""}.png`), animations: "disabled" });
          screenshots.push(`muted-${size.width}${theme === "light" ? "-light" : ""}`);

          await button("Turn voice off").click();
          await button("Talk").waitFor();
          assert.deepEqual(pageErrors, [], `${size.width} px ${theme}: browser has no page errors`);
          console.log(`voice microphone 3627 browser proof: ${size.width} px ${theme} passed`);
        }
      }
    } finally {
      await context.close();
    }
  }
  console.log(`voice microphone 3627 browser proof: PASS; ${screenshots.length} staged screenshots saved`);
} finally {
  await browser?.close();
  if (httpServer?.listening) await new Promise((resolve) => httpServer.close(resolve));
  await rm(cacheDir, { recursive: true, force: true });
}
