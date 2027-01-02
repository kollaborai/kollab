// Run after `npm run build:store` with:
//   node tests/phonelink-store-notifications-3536-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// The phone's part of the notifications in the packaged store app (#3536, #3537): what the page says after a no, and where a tap leads.
// The phone itself is played by this file. Its Swift and Kotlin halves are checked by hand on a phone.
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
  for (const [platform, viewport] of [["ios", { width: 390, height: 844 }], ["ios", { width: 820, height: 1180 }], ["android", { width: 390, height: 844 }], ["android", { width: 820, height: 1180 }]]) {
    const context = await browser.newContext({ viewport, isMobile: true, hasTouch: true, reducedMotion: "reduce" });
    const page = await context.newPage();
    page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
    await page.addInitScript((platform) => {
      window.__KOLLAB_NOTIFICATIONS__ = {
        platform,
        ...(platform === "android" ? { available: () => new Promise((resolve) => { window.__available = resolve; }) } : {}),
        enable: async () => null, // the person said no
        openSettings: async () => { window.__openedSettings = true; },
        onOpen: async (open) => { window.__tap = open; return () => {}; },
      };
      // The app's sample chat stands in for the computer's agents. This answers the settings page in front of it.
      const saved = { platforms: [platform], on: false, finished: true, approval: true, show_text: true };
      let answer = window.fetch.bind(window);
      Object.defineProperty(window, "fetch", {
        configurable: true,
        set: (next) => { answer = next; },
        get: () => async (input, init) => {
          const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
          return pathname === "/phonelink/notifications" ? Response.json(saved) : answer(input, init);
        },
      });
    }, platform);
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    const composer = page.getByRole("textbox", { name: "Message input" });
    await composer.waitFor();
    await page.evaluate(() => { // from here on it is a paired phone
      history.replaceState(null, "", "/index.html");
      document.documentElement.classList.remove("kollab-phone-demo");
      document.querySelector(".kollab-phone-banner").remove();
    });

    // A tap leads to the chat, also from another page of it. A chat that is gone changes nothing.
    await page.getByRole("button", { name: "Session Controls" }).click();
    await page.getByRole("button", { name: "Trajectory", exact: true }).click();
    const records = page.getByText("Waterfall", { exact: true });
    await records.waitFor();
    await page.evaluate(() => window.__tap({ session: "gone" }));
    await page.waitForTimeout(1_000);
    assert.ok(await records.isVisible(), "a tap for a chat that is gone left the page");
    assert.equal(await page.getByRole("alert").count(), 0, "a tap for a chat that is gone showed an error");
    await page.evaluate(() => window.__tap({ session: "demo-session" }));
    await composer.waitFor();
    assert.equal(await records.isVisible(), false, "the tap did not open the chat");

    // The person sees the chat then: the agent list and the settings do not stay on top of it.
    const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
    const dialog = page.getByRole("dialog", { name: "Settings" });
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await settings.waitFor();
    await page.evaluate(() => window.__tap({ session: "demo-session" }));
    await settings.waitFor({ state: "hidden", timeout: 15_000 });
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await settings.click();
    await dialog.waitFor();
    await page.evaluate(() => window.__tap({ session: "demo-session" }));
    await dialog.waitFor({ state: "hidden", timeout: 15_000 });

    // After a no the page says where to change it.
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await settings.click();
    const row = dialog.getByRole("navigation").getByRole("button", { name: "Notifications", exact: true });
    if (platform === "android") { // a phone without Google's services never answers with yes, and shows no row
      await dialog.getByRole("navigation").getByRole("button", { name: "Security", exact: true }).waitFor();
      assert.equal(await row.count(), 0, "the row shows before the phone said that it can get notifications");
      await page.evaluate(() => window.__available(true));
    }
    await row.click();
    await dialog.getByRole("switch", { name: "Notifications", exact: true }).click();
    await dialog.getByText(`Notifications are off for Kollab in the ${platform === "ios" ? "iPhone" : "phone"}'s settings.`).waitFor();
    await page.screenshot({ path: path.join(shots, `${platform === "ios" ? 3536 : 3537}-notifications-denied-${viewport.width}.png`), animations: "disabled" });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `overflow ${overflow}`);
    await dialog.getByRole("button", { name: "Open Settings" }).click();
    assert.equal(await page.evaluate(() => window.__openedSettings), true);
    console.log(`PASS: notifications on ${platform} at ${viewport.width} px: the tap, a chat that is gone, a no; overflow ${overflow}`);
    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}
