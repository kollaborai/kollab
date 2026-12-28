// Runs after `npm run build:store` through `npm run test:store-proof`.
// The store app runs at /index.html, not at PhoneLink's address, under a policy that refuses blob: scripts.
// This opens the packaged app there and uses every part that only the phone app has (#3334, #3667).
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const { csp } = JSON.parse(
  await readFile(path.join(repoRoot, "desktop/src-tauri/tauri.ios.conf.json"), "utf8"),
).app.security;
const mimeTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
]);

const server = createServer(async (request, response) => {
  const pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
  const file = path.resolve(mobileRoot, pathname === "/" ? "index.html" : pathname.slice(1));
  try {
    assert.ok(file.startsWith(`${mobileRoot}${path.sep}`));
    const body = await readFile(file);
    response.writeHead(200, {
      "Content-Security-Policy": csp,
      "Content-Type": mimeTypes.get(path.extname(file)) ?? "application/octet-stream",
    }).end(body);
  } catch {
    response.writeHead(404).end();
  }
});

// Every check opens the demo afresh, and all of them run, so one report names every part that is missing.
let url;
const failures = [];
const check = async (context, name, run) => {
  const page = await context.newPage();
  page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    await page.goto(url, { waitUntil: "load" });
    await page.getByRole("button", { name: "Try the Demo" }).click();
    await page.getByText("Please check the config reload path and run its focused tests.").waitFor();
    await run(page);
    console.log(`PASS ${name}`);
  } catch (error) {
    failures.push(name);
    const [reason] = String(error.message).split("\n");
    console.error(`FAIL ${name}: ${reason} Page errors: ${JSON.stringify(errors)}`);
  } finally {
    await page.close();
  }
};
const openSettings = async (page, area) => {
  const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
  if (!(await settings.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
  await settings.click();
  const dialog = page.getByRole("dialog", { name: "Settings" });
  await dialog.getByRole("button", { name: area, exact: true }).click();
  return dialog;
};

let browser;
try {
  await mkdir(screenshotDir, { recursive: true });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  url = `http://127.0.0.1:${server.address().port}/index.html`;
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: [
      "--use-fake-ui-for-media-stream",
      "--use-fake-device-for-media-stream",
      ...(process.platform === "linux" ? ["--no-sandbox"] : []),
    ],
  });

  for (const { width, height, isMobile } of [
    { width: 390, height: 844, isMobile: true },
    { width: 820, height: 1180, isMobile: false },
  ]) {
    const context = await browser.newContext({
      viewport: { width, height }, isMobile, hasTouch: true, colorScheme: "dark",
    });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    });
    const shot = (page, name) => page.screenshot({
      path: path.join(screenshotDir, `store-is-phone-${name}-${width}.png`), animations: "disabled",
    });

    await check(context, `${width}: a Learn lesson shows its picture`, async (page) => {
      await page.evaluate(() => {
        history.pushState(null, "", "/learn");
        window.dispatchEvent(new PopStateEvent("popstate"));
      });
      const picture = page.getByRole("button", { name: "Enlarge product preview" }).locator("img");
      await picture.waitFor();
      await picture.evaluate((image) => image.decode());
      await shot(page, "learn");
    });

    await check(context, `${width}: Settings has the Face ID lock`, async (page) => {
      const dialog = await openSettings(page, "Security");
      await dialog.getByRole("switch", { name: "Require Face ID", exact: true }).waitFor();
      await dialog.getByRole("switch", { name: "Require Face ID to Approve Commands" }).waitFor();
      await shot(page, "security");
    });

    if (width === 390) {
      await check(context, "390: cancelled Face ID keeps the phone lock on", async (page) => {
        const settings = page.getByRole("button", { name: "Settings", exact: true }).first();
        if (!(await settings.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
        await settings.click();
        const dialog = page.getByRole("dialog", { name: "Settings" });
        await dialog.waitFor();
        await page.evaluate(() => {
          window.__KOLLAB_BIOMETRIC_CALLS__ = [];
          const internals = window.__TAURI_INTERNALS__ ?? {};
          internals.invoke = async (command, args) => {
            if (command === "plugin:biometric|status") return { isAvailable: true, biometryType: 2 };
            if (command === "plugin:biometric|authenticate") {
              window.__KOLLAB_BIOMETRIC_CALLS__.push({ command, args });
              throw Object.assign(new Error("Authentication cancelled"), { code: "userCancel" });
            }
            return undefined;
          };
          window.__TAURI_INTERNALS__ = internals;
          localStorage.setItem("kollab.phone.security.1", JSON.stringify({
            requireAppUnlock: true,
            requireCommandApproval: true,
          }));
        });
        await dialog.getByRole("button", { name: "Security", exact: true }).click();
        const appLock = dialog.getByRole("switch", { name: "Require Face ID", exact: true });
        await appLock.waitFor();
        assert.equal(await appLock.getAttribute("aria-checked"), "true", "the app lock starts enabled");
        await appLock.tap();
        const status = dialog.getByRole("status");
        await status.waitFor();
        assert.equal((await status.textContent())?.trim(), "Face ID is needed to turn this off.");
        assert.equal(await appLock.getAttribute("aria-checked"), "true", "a cancelled prompt keeps the app lock enabled");
        const prompts = await page.evaluate(() => window.__KOLLAB_BIOMETRIC_CALLS__);
        assert.equal(prompts.length, 1, "the switch requested native authentication");
        assert.equal(prompts[0].args.reason, "Turn off this protection");
        assert.equal(prompts[0].args.allowDeviceCredential, true);
        await shot(page, "cancelled-face-id");
      });
    }

    await check(context, `${width}: a paired phone can be unpaired from Settings`, async (page) => {
      // The loader sets this bridge when it pairs. The demo has no computer, so stand in for it.
      await page.evaluate(() => {
        history.replaceState(null, "", "/index.html"); // the demo has no Computers page (#3362)
        window.__KOLLAB_APP__ = {
          ...window.__KOLLAB_APP__,
          phoneLink: {
            getState: () => ({ online: true, computer: { name: "Studio Computer", lastSeen: null } }),
            unpair: async () => {},
            closeTransport: () => {},
          },
        };
      });
      const dialog = await openSettings(page, "Computers");
      await dialog.getByText("Studio Computer").waitFor();
      await dialog.getByRole("button", { name: "Unpair This Phone" }).waitFor();
      await shot(page, "computers");
    });
    await context.close();
  }

  const context = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, colorScheme: "dark",
  });
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    // The loader sets this when it pairs: encrypted packets to the computer. This computer takes the call and
    // never answers a sound packet, so the call stays open.
    window.__calls = [];
    window.__KOLLAB_PHONE_CALL__ = (packet) => {
      window.__calls.push({ op: packet.op, micBytes: packet.mic ? atob(packet.mic).length : 0 });
      return packet.op === "call_open"
        ? Promise.resolve({ ok: true, input_rate: 16_000, output_rate: 24_000, frame_ms: 200 })
        : new Promise(() => {});
    };
    // The demo's agent has no voice. Answer for a computer that does, in front of the demo's own answers.
    let answer = window.fetch.bind(window);
    const view = { voice_session_id: "voice-1", state: "ready", generation: 1, detail: null, retryable: false };
    Object.defineProperty(window, "fetch", {
      configurable: true,
      set: (next) => { answer = next; },
      get: () => async (input, init) => {
        const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (pathname.endsWith("/commands"))
          return Response.json({ session_id: pathname.split("/").at(-2), commands: [{ name: "voice", description: "Voice", enabled: true }] });
        if (/\/sessions\/[^/]+\/voice$/.test(pathname)) return Response.json(view);
        if (pathname.endsWith("/voice/sessions/voice-1/events")) return new Response(new ReadableStream({}));
        if (pathname.endsWith("/voice/sessions/voice-1")) return Response.json({ ...view, state: "stopped" });
        return answer(input, init);
      },
    });
  });
  await check(context, "the microphone button sends this phone's sound to the computer", async (page) => {
    await page.getByRole("button", { name: "Start voice mode" }).click();
    await page.waitForFunction(
      () => window.__calls.some((call) => call.op === "call_tick" && call.micBytes === 6400), null,
    ).catch(async (error) => {
      const alert = await page.getByRole("alert").allInnerTexts();
      throw new Error(`calls ${JSON.stringify(await page.evaluate(() => window.__calls))}, on screen ${JSON.stringify(alert)}; ${error.message}`);
    });
    const edges = await page.locator('[data-slot="aui_voice-room-state"]').evaluate((state) => ({
      state: state.getBoundingClientRect().right,
      bar: state.closest('[data-slot="aui_voice-room"]').getBoundingClientRect().right,
    }));
    await page.screenshot({ path: path.join(screenshotDir, "store-is-phone-voice-390.png"), animations: "disabled" });
    assert.ok(edges.state <= edges.bar, `the voice state runs past the message box: ${JSON.stringify(edges)}`);
  });
  await context.close();
} finally {
  await browser?.close();
  server.close();
}
assert.deepEqual(failures, [], "the store app is missing parts of the phone app");
