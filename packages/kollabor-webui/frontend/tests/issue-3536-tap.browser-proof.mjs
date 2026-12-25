// Run against the store build: node tests/issue-3536-tap.browser-proof.mjs <screenshots>
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../desktop/mobile");
const output = path.resolve(process.argv[2]);
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
const server = createServer(async (req, res) => {
  const file = path.join(root, new URL(req.url, "http://localhost").pathname);
  const data = await readFile(file).catch(() => null);
  res.writeHead(data ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  res.end(data ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
await mkdir(output, { recursive: true });
let browser;
try {
  browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {});
  for (const width of [390, 1440]) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    await page.addInitScript(() => {
      window.__KOLLAB_NOTIFICATIONS__ = {
        platform: "ios", enable: async () => null,
        onOpen: async (callback) => {
          window.__notificationOpen = callback;
          callback("demo-session"); // delivered before the page has finished loading
          return () => {};
        },
      };
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
    if (!(await settings.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await settings.click();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    await dialog.waitFor();
    await page.evaluate(() => window.__notificationOpen("demo-session"));
    await dialog.waitFor({ state: "hidden" });
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    await page.screenshot({ path: path.join(output, `3536-tap-${width}.png`), animations: "disabled" });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `overflow ${overflow}`);
    console.log(`PASS: notification tap at ${width} px; overflow ${overflow}`);
    await context.close();
  }
} finally {
  await browser?.close();
  server.close();
}
