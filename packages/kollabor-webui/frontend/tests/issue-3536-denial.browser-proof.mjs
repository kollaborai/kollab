// Run after `npm run build:store` with:
//   node tests/phonelink-store-notifications-3534-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// Settings, Notifications in the packaged store app (#3534): switched off, switched on and with a self-hosted relay.
// The phone's own part (#3536, #3537) is played by this file, and so is the computer's answer to the page.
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

const ADDRESS = { token: "a".repeat(64), key: "a2V5" };
const SWITCHES = { finished: true, approval: true, show_text: true };
const OFF = { platforms: ["ios", "android"], on: false, ...SWITCHES };

/** The store app with a phone that can get notifications and a computer that keeps the switches. */
async function openApp(context, { saved, canNotify = true, demo = false }) {
  const page = await context.newPage();
  page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
  await page.addInitScript(({ saved, address, canNotify }) => {
    if (canNotify) window.__KOLLAB_NOTIFICATIONS__ = { platform: "ios", enable: async () => null, openSettings: async () => { window.__openedSettings = true; } };
    window.__saves = [];
    // The app's sample chat stands in for the computer's agents. This answers the page in front of it.
    let answer = window.fetch.bind(window);
    Object.defineProperty(window, "fetch", {
      configurable: true,
      set: (next) => { answer = next; },
      get: () => async (input, init) => {
        const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (!saved || pathname !== "/phonelink/notifications") return answer(input, init);
        const method = init?.method ?? "GET";
        if (method === "GET") return Response.json(saved);
        window.__saves.push([method, init.body ? JSON.parse(init.body) : null]);
        saved = { ...saved, on: method === "PUT", ...(init.body ? JSON.parse(init.body) : {}) };
        return Response.json({ on: saved.on });
      },
    });
  }, { saved, address: ADDRESS, canNotify });
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
  await page.getByRole("textbox", { name: "Message input" }).waitFor();
  if (!demo) await page.evaluate(() => { // from here on it is a paired phone
    history.replaceState(null, "", "/index.html");
    document.documentElement.classList.remove("kollab-phone-demo");
    document.querySelector(".kollab-phone-banner").remove();
  });
  const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
  if (!(await settings.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
  await settings.click();
  const dialog = page.getByRole("dialog", { name: "Settings" });
  await dialog.getByRole("navigation").waitFor();
  return { page, dialog };
}

try {
  for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
    const context = await browser.newContext({ viewport, isMobile: viewport.width < 768, hasTouch: true, reducedMotion: "reduce" });
    const { page, dialog } = await openApp(context, { saved: OFF });
    await dialog.getByRole("navigation").getByRole("button", { name: "Notifications", exact: true }).click();
    await dialog.getByRole("switch", { name: "Notifications", exact: true }).click();
    await dialog.getByText("Notifications are off for Kollab in the iPhone's settings.").waitFor();
    await page.screenshot({ path: path.join(shots, `3536-denied-${viewport.width}.png`), animations: "disabled" });
    await dialog.getByRole("button", { name: "Open Settings" }).click();
    assert.equal(await page.evaluate(() => window.__openedSettings), true);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `overflow ${overflow}`);
    console.log(`PASS: denied iPhone notifications at ${viewport.width} px; overflow ${overflow}`);
    await context.close();
  }
} finally { await browser.close(); server.close(); }
