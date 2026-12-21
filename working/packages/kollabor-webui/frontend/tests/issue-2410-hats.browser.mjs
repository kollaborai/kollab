// Hat gallery on a light page. Run: node tests/issue-2410-hats.browser.mjs <output-directory>
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { build } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
if (!process.argv[2]) throw new Error("Pass an output directory.");
const out = path.resolve(process.argv[2]);
fs.mkdirSync(out, { recursive: true });
const site = path.join(out, "build");
await build({ root, configFile: path.join(root, "vite.config.ts"), logLevel: "warn", build: { outDir: site, emptyOutDir: true, rollupOptions: { input: path.join(root, "gem-lab.html") } } });
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const server = http.createServer((req, res) => {
  const file = path.join(site, decodeURIComponent(new URL(req.url, "http://x").pathname));
  if (!file.startsWith(site + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return res.writeHead(404).end();
  res.setHeader("Content-Type", types[path.extname(file)] ?? "application/octet-stream");
  fs.createReadStream(file).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
let browser;
try {
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}) });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=hats`, { waitUntil: "load" });
  await page.getByRole("button", { name: "Light", exact: true }).click();
  await page.waitForSelector('[data-view="hats"] canvas');
  const [height, step] = await page.evaluate(() => [document.documentElement.scrollHeight, innerHeight]);
  for (let y = 0; y < height; y += step) {
    await page.evaluate((top) => scrollTo(0, top), y);
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve)))));
  }
  await page.evaluate(() => scrollTo(0, 0));
  await page.screenshot({ path: path.join(out, "hats-light.png"), fullPage: true, animations: "disabled" });
  console.log("PASS: hats-light.png");
} finally {
  await browser?.close();
  server.close();
}
