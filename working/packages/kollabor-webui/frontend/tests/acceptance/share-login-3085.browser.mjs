// Connected-network browser proof for the shared-login recipient picker.
// Run from the frontend folder with:
//   node tests/acceptance/share-login-3085.browser.mjs <screenshot-directory>
// The directory is optional; CHROME_PATH can point to an installed Chromium browser.
// The isolated fixture returns a connected network panel and records panel actions.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const repoRoot = path.resolve(root, "../../..");
const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const vite = await createServer({
  root,
  configFile: path.join(root, "vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, fs: { allow: [repoRoot] } },
});
let browser;
try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/*", (route) => (new URL(route.request().url()).origin === origin ? route.continue() : route.abort()));
  await page.goto(`${origin}/tests/acceptance/share-login-3085.html`);

  await page.getByText("Connected", { exact: true }).waitFor({ timeout: 30_000 }).catch(async (error) => {
    const body = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    throw new Error(`connected network did not render; body=${body}; errors=${errors.join(" | ") || "none"}; cause=${error}`);
  });
  assert.equal(await page.getByText("This folder is not on a network yet.", { exact: true }).count(), 0);
  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "share-login-3085-connected-network.png"), fullPage: true });
  }

  await page.getByRole("tab", { name: "Access" }).click();
  const recipient = page.getByRole("button", { name: "server", exact: true });
  await recipient.waitFor();
  await recipient.click();
  const apply = page.getByRole("button", { name: "Apply Share ChatGPT Login" });
  assert.equal(await apply.isEnabled(), true, "Apply should enable after choosing a recipient");
  assert.deepEqual(await page.evaluate(() => window.__shareLogin3085Proof.calls), [], "choosing a recipient must not share before Apply");
  if (outputDir) {
    await page.screenshot({ path: path.join(outputDir, "share-login-3085-recipient-selected.png"), fullPage: true });
  }

  await apply.click();
  await page.getByRole("status").filter({ hasText: "ChatGPT login shared with server" }).waitFor();
  const calls = await page.evaluate(() => window.__shareLogin3085Proof.calls);
  assert.deepEqual(calls, [
    {
      sessionId: "share-login-proof",
      panel: "connect",
      action: "share_login",
      payload: { share_login: "server" },
    },
  ]);
  assert.equal(await page.locator('[data-field="share_login"]').count(), 1, "remaining recipients should stay available after one share");
  assert.equal(await page.getByRole("button", { name: "server", exact: true }).count(), 0, "the shared device should leave the available-recipient list");
  assert.equal(await page.getByRole("button", { name: "phone", exact: true }).getAttribute("aria-pressed"), "false");
  assert.equal(await page.getByRole("button", { name: "Apply Share ChatGPT Login" }).isDisabled(), true, "Apply should reset after the share succeeds");
  assert.deepEqual(errors, []);
  if (outputDir) {
    await page.screenshot({ path: path.join(outputDir, "share-login-3085-applied.png"), fullPage: true });
  }
  console.log("PASS: connected Access state stages a recipient locally, Apply submits that recipient, and the success state renders.");
} finally {
  await browser?.close();
  await vite.close();
}
