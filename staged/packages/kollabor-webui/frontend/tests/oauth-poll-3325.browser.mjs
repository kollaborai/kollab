// Run: node tests/oauth-poll-3325.browser.mjs <output-folder>
// CHROME_PATH selects the browser executable.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? ".");
const server = await createServer({ configFile: path.join(root, "vite.config.ts"), root, logLevel: "error", server: { host: "127.0.0.1", port: 0, hmr: false } });
await server.listen();
const address = server.httpServer.address();
assert.ok(address && typeof address !== "string");
let browser;
try {
  browser = await chromium.launch({ ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  const page = await browser.newPage({ viewport: { width: 1100, height: 800 } });
  page.setDefaultTimeout(120000);
  await page.goto(`http://127.0.0.1:${address.port}/tests/oauth-poll-3325.fixture.html`, { waitUntil: "commit", timeout: 90000 });
  await page.getByRole("button", { name: "ChatGPT", exact: false }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: "Sign In With ChatGPT" }).click();
  await page.getByText("Connection interrupted. Retrying…").waitFor();
  await mkdir(output, { recursive: true });
  await page.screenshot({ path: path.join(output, "oauth-retrying.png") });
  await page.getByRole("button", { name: "Signed In" }).waitFor();
  await page.screenshot({ path: path.join(output, "oauth-signed-in.png") });
  console.log("Polling recovers after an interrupted request; screenshots saved.");
} finally {
  await browser?.close();
  await server.close();
}
