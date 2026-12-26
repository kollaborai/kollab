// Run after `npm run build:store` with:
//   node tests/phonelink-store-slow-tap-3693-browser-proof.mjs [screenshot-directory]
// CHROME_PATH optionally selects a Chromium executable.
// Real touches of a fixed length on an agent in the phone app's list: a finger that stays in its place opens the chat (#3693).
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const mobileRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../desktop/mobile");
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };
const server = createServer(async (request, response) => {
  const file = path.join(mobileRoot, new URL(request.url, "http://127.0.0.1").pathname);
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  response.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: "dark", hasTouch: true, isMobile: true });
  const page = await context.newPage();
  page.setDefaultTimeout(60_000);
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
  const finger = await context.newCDPSession(page);
  const send = (type, x, y) => finger.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
  const row = page.locator('[data-mobile="true"] [data-sidebar-agent-row]').first();
  const lifted = page.locator("body > [data-sidebar-agent-row]");
  const showList = async () => {
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await row.waitFor();
    // The list slides in; a touch needs the row's last place.
    await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect.getComputedTiming().iterations === Infinity));
    const box = await row.locator("button").first().boundingBox();
    return [box.x + box.width / 2, box.y + box.height / 2];
  };

  let [x, y] = await showList();
  await send("touchStart", x, y);
  await send("touchEnd");
  await row.waitFor({ state: "detached" });

  for (const tremble of [0, 6]) {
    [x, y] = await showList();
    await send("touchStart", x, y);
    await lifted.waitFor();
    if (tremble) await send("touchMove", x + tremble, y);
    await send("touchEnd");
    await row.waitFor({ state: "detached" });
    await lifted.waitFor({ state: "detached" });
  }

  [x, y] = await showList();
  await send("touchStart", x, y);
  await lifted.waitFor();
  await send("touchMove", x + 40, y);
  if (process.argv[2]) await page.screenshot({ path: path.join(process.argv[2], "3693-lifted-390.png") });
  await send("touchMove", x, y);
  await send("touchEnd");
  await lifted.waitFor({ state: "detached" });
  await page.waitForTimeout(500);
  assert.equal(await row.count(), 1, "a finger that dragged the row also opened its chat");
  console.log("phonelink-store-slow-tap-3693 browser proof: PASS");
} finally {
  await browser.close();
  server.close();
}
