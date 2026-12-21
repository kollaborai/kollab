// Hat gallery on a light page. Run: node tests/issue-2410-hats.browser.mjs <output-directory>
import fs from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { assertHatGalleryEvidence, HAT_PROOF_HATS } from "./issue-2410-hats-proof-checks.mjs";
import { build } from "vite";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputDirectory = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
if (!outputDirectory) throw new Error("Pass an output directory or set KOLLAB_BROWSER_ARTIFACT_DIR.");
const out = path.resolve(outputDirectory);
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
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  await page.goto(`http://127.0.0.1:${server.address().port}/gem-lab.html?view=hats`, { waitUntil: "load" });
  await page.getByRole("button", { name: "Light", exact: true }).click();
  await page.waitForSelector('[data-view="hats"] canvas');
  const [height, step] = await page.evaluate(() => [document.documentElement.scrollHeight, innerHeight]);
  for (let y = 0; y < height; y += step) {
    await page.evaluate((top) => scrollTo(0, top), y);
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve)))));
  }
  await page.waitForFunction((hats) => {
    const gallery = document.querySelector('[data-view="hats"]');
    if (!gallery || gallery.closest(".dark")) return false;
    return hats.every(({ id }) => {
      const canvas = gallery.querySelector(`[data-hat="${id}"] canvas`);
      const context = canvas?.getContext("2d");
      if (!canvas || !context || !canvas.width || !canvas.height) return false;
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
      for (let i = 3; i < pixels.length; i += 4) if (pixels[i] > 0) return true;
      return false;
    });
  }, HAT_PROOF_HATS, { timeout: 30_000 });
  const evidence = await page.evaluate((hats) => {
    const gallery = document.querySelector('[data-view="hats"]');
    return {
      light: !!gallery && !gallery.closest(".dark"),
      hats: hats.map(({ id, label }) => {
        const tile = gallery?.querySelector(`[data-hat="${id}"]`);
        const canvas = tile?.querySelector("canvas");
        const context = canvas?.getContext("2d");
        let hasPixels = false;
        if (context && canvas.width && canvas.height) {
          const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
          for (let i = 3; i < pixels.length; i += 4) {
            if (pixels[i] > 0) {
              hasPixels = true;
              break;
            }
          }
        }
        const hasLabel = [...(tile?.querySelectorAll("span") ?? [])].some((span) => span.textContent?.trim() === label);
        return { id, label: hasLabel ? label : "", hasCanvas: !!canvas, hasPixels };
      }),
    };
  }, HAT_PROOF_HATS);
  assertHatGalleryEvidence(evidence);
  await page.evaluate(() => scrollTo(0, 0));
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve)))));
  await page.screenshot({ path: path.join(out, "hats-light.png"), fullPage: true, animations: "disabled" });
  console.log("PASS: Light hat gallery rendered Bunny Ears, Glitter Tiara, Liberty Crown, Sailor, Chef, Propeller, and Santa; hats-light.png");
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
