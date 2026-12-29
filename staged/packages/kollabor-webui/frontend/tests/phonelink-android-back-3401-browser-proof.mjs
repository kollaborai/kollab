// Run after `npm run build:store` with:
//   node tests/phonelink-android-back-3401-browser-proof.mjs
// CHROME_PATH optionally selects a Chromium executable.
// Presses the Android back button in the store app's demo, the way MainActivity.kt does it, with each thing open (#3401).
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
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: "dark", reducedMotion: "reduce" });
  const page = await context.newPage();
  page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);

  const button = (name) => page.getByRole("button", { name, exact: true }).first();
  const message = page.getByRole("textbox", { name: "Message input" });
  const layers = page.locator('[data-state="open"]:is([role="dialog"], [role="menu"])');
  /** One press. True: the page did something. False: the app goes to the background. */
  const back = () => page.evaluate(() => window.__KOLLAB_BACK__());
  const closed = async (name) => {
    assert.equal(await back(), true, name);
    await layers.first().waitFor({ state: "detached" });
    await message.waitFor();
    console.log(`PASS: back closes ${name}`);
  };

  await message.waitFor();
  assert.equal(await back(), false, "back on the chat leaves the app");

  await button("Toggle Sidebar").click();
  await layers.first().waitFor();
  await closed("the sidebar");

  await button("Session Controls").click();
  await layers.first().waitFor();
  await closed("the Session sheet");

  for (const view of ["Terminal", "Code Editor", "Git", "Gallery"]) {
    await button("Session Controls").click();
    await button(view).click();
    await layers.first().waitFor({ state: "detached" });
    await message.waitFor({ state: "hidden" });
    await closed(`the ${view} view`);
  }

  await button("Toggle Sidebar").click();
  await button("Settings").click();
  const areas = page.getByRole("dialog").getByRole("navigation");
  await areas.getByRole("button", { name: "Voice", exact: true }).click();
  await button("Back to settings areas").waitFor();
  assert.equal(await back(), true);
  await areas.getByRole("button", { name: "Voice", exact: true }).waitFor();
  console.log("PASS: back goes from a settings area to the list of areas");
  while (await layers.count()) {
    assert.equal(await back(), true);
    await page.waitForTimeout(500);
  }
  await message.waitFor();
  console.log("PASS: back closes Settings");

  await button("Toggle Sidebar").click();
  await button("Help").click();
  await page.getByRole("menuitem", { name: /What.s New/ }).click();
  await message.waitFor({ state: "hidden" });
  while (await layers.count()) {
    assert.equal(await back(), true);
    await page.waitForTimeout(500);
  }
  await closed("What's New");
  assert.equal(await back(), false, "back on the chat leaves the app, also after What's New");

  assert.deepEqual(errors, []);
  console.log("PASS: with nothing open, back leaves the app");
} finally {
  await browser.close();
  server.close();
}
