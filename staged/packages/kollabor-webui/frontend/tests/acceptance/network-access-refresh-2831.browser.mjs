// #2831: a pending join request appears in Network → Access while its join code remains visible.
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
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 960, height: 780 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
  await page.goto(`${origin}/tests/acceptance/network-access-refresh-2831.html`);
  await page.getByText("New device · laptop").waitFor({ timeout: 10_000 }).catch(async () => {
    throw new Error(`pending request did not render; body=${(await page.locator("body").innerText()).replace(/\s+/g, " ")}; errors=${errors.join(" | ") || "none"}`);
  });
  await page.getByText("SAMPLE-CODE").waitFor();
  await page.getByRole("button", { name: "Accept" }).waitFor();
  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "network-access-refresh-2831.png"), fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log("PASS: the issuer request and Accept action appear automatically while the join code remains visible.");
} finally {
  await browser?.close();
  await vite.close();
}
