// Usage: node tests/issue-2172-computer-links-browser-proof.mjs <output folder>
// Stages a phone chat link and saves the open dialog at 390px.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("Pass an output folder");
await mkdir(output, { recursive: true });
const cache = await mkdtemp(path.join(os.tmpdir(), "links-proof-"));
let server;
let browser;
try {
  const vite = await openVite({ cacheDir: path.join(cache, "cache"), configLoader: "runner", optimizeDeps: { entries: ["tests/issue-2172-computer-links-browser-fixture.tsx"] } });
  server = vite.server;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.route("**/relay/v1/phone/proof", (route) => route.fulfill({ contentType: "text/html", body: '<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="root"></div><script type="module" src="/tests/issue-2172-computer-links-browser-fixture.tsx"></script></body></html>' }));
  await page.goto(`${vite.baseUrl}/relay/v1/phone/proof`);
  await page.getByRole("link", { name: "http://localhost:3000/" }).click();
  await page.getByRole("dialog", { name: "This address runs on your computer" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Open on Computer" }).count(), 1);
  assert.equal(await page.getByRole("button", { name: "Copy Link" }).count(), 1);
  await page.screenshot({ path: path.join(output, "computer-link-390.png"), animations: "disabled" });
  console.log("PASS: computer-link-390.png");
} finally {
  if (browser) await browser.close();
  if (server) await server.close();
  await rm(cache, { recursive: true, force: true });
}
