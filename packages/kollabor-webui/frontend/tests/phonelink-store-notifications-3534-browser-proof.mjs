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
    if (canNotify) window.__KOLLAB_NOTIFICATIONS__ = { platform: "ios", enable: async () => address };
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
  for (const viewport of [{ width: 390, height: 844 }, { width: 820, height: 1180 }]) {
    const context = await browser.newContext({
      viewport, isMobile: viewport.width < 768, hasTouch: true, colorScheme: "dark", reducedMotion: "reduce",
    });
    const shot = (page, name) => page.screenshot({
      path: path.join(shots, `3534-notifications-${name}-${viewport.width}.png`), animations: "disabled",
    });
    const pages = async (dialog) => (await dialog.getByRole("navigation").getByRole("button").allInnerTexts())
      .map((text) => text.trim());
    const openPage = (dialog) =>
      dialog.getByRole("navigation").getByRole("button", { name: "Notifications", exact: true }).click();

    const without = await openApp(context, { saved: OFF, canNotify: false });
    const names = await pages(without.dialog);
    assert.ok(names.includes("Security") && !names.includes("Notifications"), `an app that cannot get them: ${names}`);
    await without.page.close();

    const off = await openApp(context, { saved: OFF });
    const list = await pages(off.dialog);
    assert.equal(list[list.indexOf("Notifications") + 1], "Security", `the page is above Security: ${list}`);
    await shot(off.page, "list");
    await openPage(off.dialog);
    const main = off.dialog.getByRole("switch", { name: "Notifications", exact: true });
    await main.waitFor();
    assert.equal(await off.dialog.getByRole("switch").count(), 1, "only the first switch shows while it is off");
    await shot(off.page, "off");
    await main.click();
    await off.dialog.getByRole("switch", { name: "Show What It Says" }).waitFor();
    assert.equal(await off.dialog.getByRole("switch", { checked: true }).count(), 4, "all four are on");
    assert.deepEqual(await off.page.evaluate(() => window.__saves), [["PUT", { platform: "ios", ...ADDRESS, ...SWITCHES }]]);
    await shot(off.page, "on");
    const overflow = await off.page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `the page is ${overflow} px too wide`);
    await off.page.close();

    const selfHosted = await openApp(context, { saved: { ...OFF, platforms: [] } });
    await openPage(selfHosted.dialog);
    await selfHosted.dialog.getByText("Notifications need the relay of kollabor.ai.").waitFor();
    assert.equal(await selfHosted.dialog.getByRole("switch").count(), 0);
    await shot(selfHosted.page, "self-hosted");
    await selfHosted.page.close();

    const on = await openApp(context, { saved: { ...OFF, on: true, approval: false } });
    assert.deepEqual(
      await on.page.evaluate(() => window.__saves),
      [["PUT", { platform: "ios", ...ADDRESS, ...SWITCHES, approval: false }]],
      "an app that is on sends its token when it starts",
    );
    await on.page.close();

    const demo = await openApp(context, { saved: null, demo: true });
    await openPage(demo.dialog);
    await demo.dialog.getByText("Pair a computer to use Notifications.").waitFor();
    await context.close();
    console.log(`PASS: Settings, Notifications at ${viewport.width} px`);
  }
} finally {
  await browser.close();
  server.close();
}
