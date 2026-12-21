// Run after npm run build: node tests/issue-3032-voice-proof.mjs <output folder>
// Stages a missing voice server without starting an engine or requesting a microphone.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const output = path.resolve(process.argv[2] ?? "voice-proof");
await mkdir(output, { recursive: true });
const server = await createServer({ server: { host: "127.0.0.1", port: 17032, strictPort: true, hmr: false }, logLevel: "error" });
let browser;
try {
  await server.listen();
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: ["--no-sandbox"] });
  const page = await browser.newPage({ viewport: { width: 960, height: 360 } });
  await page.route("**/issue-3032-proof.html", (route) => route.fulfill({ contentType: "text/html", body: '<div id="root"></div><script type="module" src="/tests/issue-3032-voice-proof.tsx"></script>' }));
  await page.goto("http://127.0.0.1:17032/issue-3032-proof.html");
  await page.getByText(/brew install livekit/).waitFor();
  assert.equal(await page.getByRole("button", { name: "Start voice" }).isDisabled(), true);
  await page.screenshot({ path: path.join(output, "voice-missing-server.png") });
  console.log("Saved voice-missing-server.png");
} finally {
  await browser?.close();
  await server.close();
}
