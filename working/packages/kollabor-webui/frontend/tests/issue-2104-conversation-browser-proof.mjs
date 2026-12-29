// Run after `npm run build`: node tests/issue-2104-conversation-browser-proof.mjs <output folder>
// This proof captures conversion reuse and stable useChatStore actions while a real React tree receives chat stream appends.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputRoot = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "issue-2104-conversation-proof"));
const screenshotPath = path.join(outputRoot, "ui-proof", "issue-2104-conversation-memo.png");
const cacheRoot = await mkdtemp(path.join(os.tmpdir(), "issue-2104-conversation-vite-"));

await mkdir(path.dirname(screenshotPath), { recursive: true });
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
    optimizeDeps: {
      entries: ["tests/issue-2104-conversation-browser-fixture.tsx"],
      include: ["react", "react-dom", "react-dom/client", "react/jsx-runtime", "react/jsx-dev-runtime", "@assistant-ui/react"],
    },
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
  const page = await browser.newPage({ viewport: { width: 960, height: 540 }, deviceScaleFactor: 1 });
  const pageErrors = [];
  const consoleErrors = [];
  const failedRequests = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
  });
  page.on("requestfailed", (request) => failedRequests.push(`${request.url()}: ${request.failure()?.errorText ?? "unknown failure"}`));
  await page.addInitScript(() => {
    window.__issue2104Proof = {
      appends: 0,
      complete: false,
      repositoryConversionPasses: 0,
      settledToolArgumentSerializations: 0,
      stableActionCount: 0,
      stableActionTotal: 0,
    };
    const originalStringify = JSON.stringify;
    JSON.stringify = function (value, ...rest) {
      if (typeof value === "object" && value !== null && value.issue2104TrackedToolArg === true) {
        window.__issue2104Proof.settledToolArgumentSerializations += 1;
      }
      return originalStringify.call(JSON, value, ...rest);
    };
  });
  await page.route("**/issue-2104-conversation-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Conversation streaming proof</title></head><body><div id="root"></div><script type="module" src="/tests/issue-2104-conversation-browser-fixture.tsx"></script></body></html>',
  }));
  const navigation = await page.goto(`http://127.0.0.1:${address.port}/issue-2104-conversation-proof.html`, { waitUntil: "commit" });
  try {
    await page.getByText("Streaming complete").waitFor({ timeout: 90_000 });
  } catch (error) {
    const body = await page.locator("body").innerText().catch(() => "<no rendered body>");
    throw new Error(`${error instanceof Error ? error.message : String(error)}; navigation status: ${navigation?.status()}; page URL: ${page.url()}; page errors: ${JSON.stringify(pageErrors)}; console errors: ${JSON.stringify(consoleErrors)}; failed requests: ${JSON.stringify(failedRequests)}; body: ${body}`);
  }

  const proof = await page.evaluate(() => window.__issue2104Proof);
  assert.equal(proof.appends, 100, "the fixture applies 100 row.append events");
  assert.equal(proof.repositoryConversionPasses, 101, "the repository is converted for the initial snapshot and each append");
  assert.equal(proof.settledToolArgumentSerializations, 50, "each settled tool argument is serialized once across streaming");
  assert.equal(proof.stableActionCount, 7, "all seven useChatStore actions keep their identity across snapshots");
  assert.equal(proof.stableActionTotal, 7);
  assert.equal(await page.getByTestId("tool-serializations").textContent(), "50 / 50");
  assert.equal(await page.getByTestId("stable-actions").textContent(), "7 / 7");
  assert.deepEqual(pageErrors, [], "the conversation proof renders without browser errors");

  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  console.log("issue-2104 conversation browser proof: PASS; 100 appends; 50 settled argument serializations; 7/7 stable actions; screenshot saved under ui-proof/");
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheRoot, { recursive: true, force: true });
}
