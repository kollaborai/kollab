// Run after `npm run build:store` with:
//   node tests/phonelink-store-lock-3630-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// The app lock of the packaged store app (#3630): it covers whatever is open, takes a tap, and gives back what was open.
// This file plays the phone's Face ID and the time away. The sample chat stands in for a paired computer.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync } from "node:fs";
import { mkdtemp, mkdir, readFile, readdir, rm } from "node:fs/promises";
import { createServer } from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileSource = path.resolve(frontendRoot, "../../../desktop/mobile");
const storeRoot = await mkdtemp(path.join(os.tmpdir(), "kollab-store-lock-3630-"));
const shots = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-store-lock-3630-proof"));
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };
let server;
let browser;

try {
  const buildArgs = ["--outDir", storeRoot];
  const build = spawnSync(process.execPath, ["scripts/build-store.mjs", ...buildArgs], {
    cwd: frontendRoot,
    encoding: "utf8",
  });
  assert.equal(build.status, 0, `PhoneLink store proof build failed (${build.status})\n${build.stdout}\n${build.stderr}`);
  const appRoot = path.join(storeRoot, "dist/phonelink/app");
  assert.ok((await readdir(appRoot)).includes("phone-app.js"), "the packaged phone app was not staged");
  for (const name of ["index.html", "app.js", "invite.js"])
    copyFileSync(path.join(mobileSource, name), path.join(storeRoot, name));

  server = createServer(async (request, response) => {
    const file = path.join(storeRoot, new URL(request.url, "http://127.0.0.1").pathname);
    const body = await readFile(file).catch(() => null);
    response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
    response.end(body ?? undefined);
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  await mkdir(shots, { recursive: true });
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });

  for (const viewport of [{ width: 390, height: 844 }, { width: 820, height: 1180 }]) {
    const context = await browser.newContext({ viewport, isMobile: true, hasTouch: true, reducedMotion: "reduce" });
    const page = await context.newPage();
    page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
    await page.addInitScript(() => {
      window.__TAURI_INTERNALS__ = {
        invoke: async (command) => {
          if (command === "plugin:biometric|status") return { isAvailable: true, biometryType: 2 };
          if (command === "plugin:biometric|authenticate" && window.__face) return null;
          throw new Error(`no ${command} here`);
        },
      };
      const clock = Date.now.bind(Date);
      let ahead = 0;
      Date.now = () => clock() + ahead;
      window.__leaveFor = (minutes) => {
        for (const state of ["hidden", "visible"]) {
          Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
          document.dispatchEvent(new Event("visibilitychange"));
          ahead += minutes * 60_000;
        }
      };
    });
    await page.route("**/dist/phonelink/app/phone-app.js", async (route) => {
      await page.evaluate(() => history.replaceState(null, "", "/index.html")); // from here on it is a paired phone
      await route.continue();
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    await page.evaluate(() => {
      document.documentElement.classList.remove("kollab-phone-demo");
      document.querySelector(".kollab-phone-banner").remove();
    });

    const lock = page.getByRole("dialog", { name: "Kollab is locked." });
    const unlock = lock.getByRole("button", { name: "Unlock", exact: true });
    const lockCovers = async (what) => {
      await page.getByText("Kollab is locked.").waitFor();
      const seen = await page.evaluate(() => {
        const screen = document.querySelector('[aria-labelledby="phone-biometric-lock-title"]');
        const spots = [[0.5, 0.02], [0.03, 0.5], [0.5, 0.5], [0.97, 0.5], [0.2, 0.2], [0.8, 0.8], [0.5, 0.98]];
        return spots.map(([x, y]) => document.elementFromPoint(innerWidth * x, innerHeight * y)).filter((spot) => !screen.contains(spot)).map((spot) => spot?.outerHTML.slice(0, 120));
      });
      assert.deepEqual(seen, [], `${what} lies over the lock`);
      assert.equal(await unlock.count(), 1, `a screen reader does not find Unlock while ${what} is open`);
      // The keyboard goes to the lock, also out of an open page that holds on to it, and does not come back.
      await page.waitForFunction(() => document.activeElement.closest('[aria-labelledby="phone-biometric-lock-title"]'));
      for (let press = 0; press < 4; press += 1) {
        await page.keyboard.press("Tab");
        assert.ok(await page.evaluate(() => document.activeElement === document.body || document.activeElement.closest('[aria-labelledby="phone-biometric-lock-title"]')), `the keyboard reaches ${what} under the lock`);
      }
    };

    const list = page.getByRole("dialog", { name: "Sidebar" });
    const settings = page.getByRole("dialog", { name: "Settings" });
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().tap();
    await list.waitFor();
    for (const [what, opened] of [["the agent list", list], ["the settings page", settings]]) {
      await page.evaluate(() => window.__leaveFor(6));
      await lockCovers(what);
      await page.screenshot({ path: path.join(shots, `3630-lock-over-${what.split(" ").at(-1)}-${viewport.width}.png`), animations: "disabled" });
      await page.evaluate(() => { window.__face = false; });
      await unlock.tap();
      await page.getByText("Couldn’t unlock Kollab. Try again.").waitFor();
      await page.evaluate(() => { window.__face = true; });
      await unlock.tap();
      await lock.waitFor({ state: "hidden" });
      assert.equal(await opened.getAttribute("data-state"), "open", `unlocking closed ${what}`);
      if (opened === list) await list.getByRole("button", { name: "Settings", exact: true }).tap();
      await settings.waitFor();
    }

    // A page that opens by itself while Kollab is locked, here the news after an update, does not hide the lock either.
    await page.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "0.1.0" }));
      localStorage.setItem("kollab.phone.hidden-at.1", "1"); // left long ago
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("dialog", { name: /^What’s New in/, includeHidden: true }).waitFor({ state: "attached" });
    await lockCovers("a page that opened by itself");
    console.log(`PASS: the app lock at ${viewport.width} px covers the agent list, the settings and a page that opens later`);
    await context.close();
  }
} finally {
  await browser?.close();
  if (server) await new Promise((resolve) => server.close(resolve));
  await rm(storeRoot, { recursive: true, force: true });
}
