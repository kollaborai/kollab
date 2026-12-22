// Capture the App Store and Google Play screenshots from the store build's demo mode.
// Run from packages/kollabor-webui/frontend after `KOLLAB_STORE_BUILD=1 npm run build:store`:
//   node scripts/store-screenshots.mjs <output-directory>
// CHROME_PATH optionally selects a Chromium executable. See docs/store/screenshots.md.
import assert from "node:assert/strict";
import { access, mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const outDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/store-screenshots"));
// CSS pixels x 3 = the store's required pixel size.
const devices = [
  { name: "iphone-6.9", width: 440, height: 956 }, // 1320 x 2868
  { name: "iphone-6.5", width: 428, height: 926 }, // 1284 x 2778
  { name: "play-phone", width: 360, height: 640 }, // 1080 x 1920
];
const types = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
  [".webmanifest", "application/manifest+json; charset=utf-8"],
  [".woff2", "font/woff2"],
]);

await access(path.join(mobileRoot, "dist/phonelink/app/phone-app.js"));
await mkdir(outDir, { recursive: true });
const server = createServer(async (request, response) => {
  const pathname = new URL(request.url ?? "/", "http://127.0.0.1").pathname;
  const file = path.resolve(mobileRoot, pathname === "/" ? "index.html" : `.${decodeURIComponent(pathname)}`);
  if (!file.startsWith(`${mobileRoot}${path.sep}`)) return void response.writeHead(403).end();
  try {
    const body = await readFile(file);
    response.writeHead(200, { "Content-Type": types.get(path.extname(file)) ?? "application/octet-stream" }).end(body);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const baseUrl = `http://127.0.0.1:${server.address().port}/index.html`;
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  for (const device of devices) {
    const context = await browser.newContext({
      viewport: { width: device.width, height: device.height },
      deviceScaleFactor: 3,
      isMobile: true,
      hasTouch: true,
      colorScheme: "dark",
    });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    });
    const page = await context.newPage();
    // A plain date, so the agent's gem wears no seasonal hat in long-lived store images.
    await page.clock.setFixedTime(new Date("2027-05-20T12:00:00Z"));
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const shot = async (index, name) => {
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      await page.screenshot({ path: path.join(outDir, `${device.name}-${index}-${name}.png`), animations: "disabled" });
    };
    const view = async (name) => {
      await page.getByRole("button", { name: "Session Controls" }).click();
      await page.getByTestId(`${name}-tab`).click();
    };

    await page.goto(baseUrl, { waitUntil: "load" });
    await page.getByRole("button", { name: "Try the Demo" }).waitFor();
    await page.screenshot({ path: path.join(outDir, `${device.name}-4-start.png`), animations: "disabled" });
    await page.getByRole("button", { name: "Try the Demo" }).click();
    await page.locator("#root").getByText("I traced the reload path", { exact: false }).waitFor({ timeout: 60000 });
    // The agent's gem sits beside the composer; wait for it to paint.
    await page.locator('[data-slot="kollab_composer-gem"] svg, [data-slot="kollab_composer-gem"] img, [data-slot="kollab_composer-gem"] canvas').first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(1500);
    await shot(1, "chat");
    await view("terminal");
    await page.locator(".xterm-screen").waitFor();
    await page.waitForFunction(() => window.__KOLLAB_DEMO_DIAGNOSTICS__?.socketUrls.length === 1, null, { timeout: 30000 });
    await page.waitForTimeout(1500); // let the demo terminal finish printing
    await shot(2, "terminal");
    await view("code");
    await page.locator("[data-code-view]").waitFor();
    const sidebar = page.getByRole("button", { name: "Files sidebar" });
    if (await sidebar.count()) await sidebar.click();
    await page.locator('[data-file-row-id="/demo/workspace/src"]').click();
    await page.locator('[data-file-row-id="/demo/workspace/src/reload.py"]').click();
    await page.getByText("def reload_config", { exact: false }).waitFor({ timeout: 30000 });
    // Close the file list so the open file shows.
    const row = page.locator('[data-file-row-id="/demo/workspace/src/reload.py"]');
    for (let i = 0; i < 2 && (await sidebar.count()) && (await row.isVisible()); i++) {
      await sidebar.click();
      await page.waitForTimeout(400);
    }
    await page.getByText("def reload_config", { exact: false }).waitFor();
    await shot(3, "files");
    assert.deepEqual(errors, [], `${device.name}: page errors`);
    await context.close();
    console.log(`PASS ${device.name}: 4 screenshots at ${device.width * 3} x ${device.height * 3}`);
  }
} finally {
  await browser.close();
  server.close();
}
