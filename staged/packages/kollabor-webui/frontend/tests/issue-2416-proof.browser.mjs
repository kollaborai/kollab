// Run: node tests/issue-2416-proof.browser.mjs <output directory>
// Saves issue-2416-portrait.png after a real idle paint and fallback remount.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { chromium } from "playwright-core";
import { build } from "vite";

const output = process.argv[2];
if (!output) throw new Error("Pass an output directory");
fs.mkdirSync(output, { recursive: true });
const site = path.resolve(output, "site");
await build({ configFile: "vite.config.ts", logLevel: "warn", build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.resolve("tests/issue-2416-proof.html") } } });
const server = http.createServer((req, res) => {
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://local").pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return res.writeHead(404).end();
  res.setHeader("Content-Type", file.endsWith(".js") ? "text/javascript" : "text/html");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || chromium.executablePath() });
try {
  const page = await browser.newPage({ viewport: { width: 800, height: 500 } });
  await page.addInitScript(() => { Math.random = () => 0.99; });
  await page.goto(`http://127.0.0.1:${server.address().port}/tests/issue-2416-proof.html`);
  await page.waitForFunction(() => document.body.dataset.saved === "yes", { timeout: 5000 });
  await page.getByRole("button", { name: "Show saved portrait" }).click();
  const portrait = page.getByRole("img", { name: "Saved portrait" });
  await portrait.waitFor();
  assert.ok((await portrait.getAttribute("src"))?.startsWith("blob:"));
  await page.screenshot({ path: path.join(output, "issue-2416-portrait.png") });
  console.log("PASS: short visit saved a portrait and fallback displayed it");
} finally {
  await browser.close();
  server.close();
}
