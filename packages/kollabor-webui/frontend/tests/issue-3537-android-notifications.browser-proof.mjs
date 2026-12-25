// Run after `npm run build:store` with:
//   node tests/phonelink-store-notifications-3536-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// The iPhone's part of the notifications in the packaged store app (#3536): what the page says after a no, and where a tap leads.
// The iPhone itself is played by this file. Its Swift half is checked by hand on a phone.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const shots = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };
const server = createServer(async (request, response) => {
  const file = path.join(mobileRoot, new URL(request.url, "http://127.0.0.1").pathname);
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  response.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
await mkdir(shots, { recursive: true });
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
    const context = await browser.newContext({ viewport, isMobile: true, hasTouch: true, reducedMotion: "reduce" });
    const page = await context.newPage();
    page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
    await page.addInitScript(() => {
      window.__KOLLAB_NOTIFICATIONS__ = {
        platform: "android",
        available: () => new Promise(resolve => { window.__available = resolve; }),
        enable: async () => null, // the person said no
        openSettings: async () => { window.__openedSettings = true; },
        onOpen: async (open) => { window.__tap = open; return () => {}; },
      };
      // The app's sample chat stands in for the computer's agents. This answers the settings page in front of it.
      const saved = { platforms: ["android"], on: false, finished: true, approval: true, show_text: true };
      let answer = window.fetch.bind(window);
      Object.defineProperty(window, "fetch", {
        configurable: true,
        set: (next) => { answer = next; },
        get: () => async (input, init) => {
          const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
          return pathname === "/phonelink/notifications" ? Response.json(saved) : answer(input, init);
        },
      });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    const composer = page.getByRole("textbox", { name: "Message input" });
    await composer.waitFor();
    await page.evaluate(() => { // from here on it is a paired phone
      history.replaceState(null, "", "/index.html");
      document.documentElement.classList.remove("kollab-phone-demo");
      document.querySelector(".kollab-phone-banner").remove();
    });

    // After a no the page says where to change it.
    const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
    if (!(await settings.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await settings.click();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    const row = dialog.getByRole("navigation").getByRole("button", { name: "Notifications", exact: true });
    assert.equal(await row.count(), 0, "row hidden while availability is pending");
    await page.evaluate(() => window.__available(true));
    await row.waitFor();
    await row.click();
    await dialog.getByRole("switch", { name: "Notifications", exact: true }).click();
    await dialog.getByText("Notifications are off for Kollab in the phone's settings.").waitFor();
    await page.screenshot({ path: path.join(shots, `3537-notifications-denied-${viewport.width}.png`), animations: "disabled" });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `overflow ${overflow}`);
    await dialog.getByRole("button", { name: "Open Settings" }).click();
    assert.equal(await page.evaluate(() => window.__openedSettings), true);
    console.log(`PASS: notifications on Android at ${viewport.width} px: pending hidden, a no and settings; overflow ${overflow}`);
    const unavailable = await context.newPage();
    unavailable.setDefaultTimeout(60_000);
    await unavailable.addInitScript(() => {
      window.__KOLLAB_NOTIFICATIONS__ = {
        platform: "android", available: async () => { window.__checked = true; return false; }, enable: async () => null,
      };
    });
    await unavailable.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await unavailable.getByRole("textbox", { name: "Message input" }).waitFor();
    await unavailable.evaluate(() => {
      history.replaceState(null, "", "/index.html");
      document.documentElement.classList.remove("kollab-phone-demo");
      document.querySelector(".kollab-phone-banner").remove();
    });
    const otherSettings = unavailable.getByRole("button", { name: "Settings", exact: true }).first();
    if (!(await otherSettings.isVisible())) await unavailable.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await otherSettings.click();
    await unavailable.waitForFunction(() => window.__checked === true);
    const otherDialog = unavailable.getByRole("dialog", { name: "Settings" });
    await otherDialog.getByRole("navigation").getByRole("button", { name: "Security", exact: true }).waitFor();
    assert.equal(await otherDialog.getByRole("navigation").getByRole("button", { name: "Notifications", exact: true }).count(), 0, "row hidden when unavailable");
    console.log(`PASS: unavailable Android notifications hidden at ${viewport.width} px`);
    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}
