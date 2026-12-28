// Browser proof for #3667: the Security switch and a looser approval mode both keep their old value when Face ID is cancelled.
// Builds the phone store bundle in a temporary directory, then runs:
//   node tests/issue-3667-lock-off-browser-proof.mjs [screenshot-directory]
// Captures the enabled, cancelled, confirmed, and re-enabled Security switch plus the cancelled Approval Mode at 390px.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/issue-3667-lock-off-proof"));
let buildRoot;
const mimeTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
]);

const server = createServer(async (request, response) => {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
  } catch {
    response.writeHead(400).end();
    return;
  }
  const relative = pathname === "/" ? "index.html" : pathname.slice(1);
  const builtAsset = relative === "loader.js" || relative.startsWith("dist/");
  const root = builtAsset ? buildRoot : mobileRoot;
  const file = path.resolve(root, relative);
  if (file !== root && !file.startsWith(`${root}${path.sep}`)) {
    response.writeHead(403).end();
    return;
  }
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, {
    "Content-Type": mimeTypes.get(path.extname(file)) ?? "application/octet-stream",
  }).end(body ?? undefined);
});

await mkdir(screenshotDir, { recursive: true });
let browser;
try {
  buildRoot = await mkdtemp(path.join(os.tmpdir(), "kollab-phone-3667-store-"));
  const build = spawnSync(process.execPath, ["scripts/build-store.mjs", "--outDir", buildRoot], {
    cwd: frontendRoot,
    encoding: "utf8",
    maxBuffer: 10 * 1024 * 1024,
  });
  assert.equal(build.status, 0, `node scripts/build-store.mjs --outDir <temporary directory> failed\n${build.stdout}\n${build.stderr}`);
  for (const asset of ["loader.js", "dist/phonelink/app/phone-app.js", "dist/phonelink/app/phone-app.css"])
    await access(path.join(buildRoot, asset));
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    colorScheme: "dark",
    reducedMotion: "reduce",
  });
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    let currentFetch = window.fetch.bind(window);
    Object.defineProperty(window, "fetch", {
      configurable: true,
      get: () => async (input, init) => {
        const response = await currentFetch(input, init);
        const value = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
        const request = new URL(value, location.href);
        const method = init?.method ?? (input instanceof Request ? input.method : "GET");
        if (method !== "GET" || (request.pathname !== "/sessions" && request.pathname !== "/sessions/demo-session")) return response;
        const body = await response.json();
        const withDefaultMode = (session) => ({ ...session, approval_mode: "default" });
        return Response.json(request.pathname === "/sessions"
          ? { ...body, sessions: body.sessions.map(withDefaultMode) }
          : withDefaultMode(body));
      },
      set: (next) => { currentFetch = next; },
    });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(30_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
  await page.getByRole("button", { name: "Try the Demo" }).click();
  await page.getByRole("textbox", { name: "Message input" }).waitFor();
  await page.evaluate(() => {
    window.__KOLLAB_BIOMETRIC_CALLS__ = [];
    window.__KOLLAB_BIOMETRIC_CANCEL__ = true;
    const internals = window.__TAURI_INTERNALS__ ?? {};
    internals.invoke = async (command, args) => {
      if (command === "plugin:biometric|status") return { isAvailable: true, biometryType: 2 };
      if (command === "plugin:biometric|authenticate") {
        window.__KOLLAB_BIOMETRIC_CALLS__.push({ command, args });
        if (window.__KOLLAB_BIOMETRIC_CANCEL__) {
          throw Object.assign(new Error("Authentication cancelled"), { code: "userCancel" });
        }
      }
      return undefined;
    };
    window.__TAURI_INTERNALS__ = internals;
  });

  const settingsButton = page.getByRole("button", { name: "Settings", exact: true }).first();
  if (!(await settingsButton.isVisible())) {
    await page.getByRole("button", { name: "Toggle Sidebar", exact: true }).first().click();
  }
  await settingsButton.click();
  const settings = page.getByRole("dialog", { name: "Settings" });
  await settings.waitFor();
  await page.evaluate(() => {
    localStorage.setItem("kollab.phone.security.1", JSON.stringify({
      requireAppUnlock: true,
      requireCommandApproval: true,
    }));
  });
  await settings.getByRole("button", { name: "Security", exact: true }).click();
  const appLock = settings.getByRole("switch", { name: "Require Face ID", exact: true });
  await appLock.waitFor();
  assert.equal(await appLock.getAttribute("aria-checked"), "true", "the app lock starts enabled");
  await page.screenshot({ path: path.join(screenshotDir, "security-enabled-390.png"), animations: "disabled" });

  await appLock.tap();
  const refusal = settings.getByRole("status");
  await refusal.getByText("Face ID is needed to turn this off.", { exact: true }).waitFor();
  assert.equal(await appLock.getAttribute("aria-checked"), "true", "cancellation keeps the app lock enabled");
  let prompts = await page.evaluate(() => window.__KOLLAB_BIOMETRIC_CALLS__);
  assert.equal(prompts.length, 1, "turning the switch off asks for native authentication");
  assert.equal(prompts[0].args.reason, "Turn off this protection");
  assert.equal(prompts[0].args.allowDeviceCredential, true);
  await page.screenshot({ path: path.join(screenshotDir, "security-cancelled-390.png"), animations: "disabled" });
  console.log("PASS: cancelled Face ID keeps the phone lock on and shows its feedback");

  await page.evaluate(() => { window.__KOLLAB_BIOMETRIC_CANCEL__ = false; });
  await appLock.tap();
  await page.waitForFunction(() => document.querySelector('[role="switch"][aria-label="Require Face ID"]')?.getAttribute("aria-checked") === "false");
  assert.equal((await page.evaluate(() => JSON.parse(localStorage.getItem("kollab.phone.security.1")))).requireAppUnlock, false);
  prompts = await page.evaluate(() => window.__KOLLAB_BIOMETRIC_CALLS__);
  assert.equal(prompts.length, 2, "confirming the prompt turns the app lock off");
  await page.screenshot({ path: path.join(screenshotDir, "security-confirmed-390.png"), animations: "disabled" });
  await appLock.tap();
  await page.waitForFunction(() => document.querySelector('[role="switch"][aria-label="Require Face ID"]')?.getAttribute("aria-checked") === "true");
  prompts = await page.evaluate(() => window.__KOLLAB_BIOMETRIC_CALLS__);
  assert.equal(prompts.length, 2, "turning the switch back on does not ask for authentication");
  await page.screenshot({ path: path.join(screenshotDir, "security-reenabled-390.png"), animations: "disabled" });
  console.log("PASS: confirmation turns the phone lock off, and turning it back on asks nothing");

  await page.keyboard.press("Escape");
  await settings.waitFor({ state: "detached" });
  await page.getByRole("button", { name: "Session Controls", exact: true }).click();
  const defaultMode = page.getByRole("button", { name: "Approval mode: Default", exact: true });
  await defaultMode.waitFor();
  const writesBefore = await page.evaluate(() => window.__KOLLAB_DEMO_DIAGNOSTICS__?.writes.length ?? -1);
  assert.notEqual(writesBefore, -1, "the demo transport write counter is available");
  await page.evaluate(() => {
    window.__KOLLAB_BIOMETRIC_CALLS__ = [];
    window.__KOLLAB_BIOMETRIC_CANCEL__ = true;
  });
  await defaultMode.click();
  const options = page.getByRole("group", { name: "Approval mode", exact: true });
  await options.getByRole("button", { name: "Trust All", exact: true }).click();
  await page.getByText("Approval needs Face ID.", { exact: true }).last().waitFor();
  assert.equal(await page.getByRole("button", { name: "Approval mode: Default", exact: true }).count(), 1,
    "cancellation keeps the previous approval mode");
  prompts = await page.evaluate(() => window.__KOLLAB_BIOMETRIC_CALLS__);
  assert.equal(prompts.length, 1, "a looser approval mode asks for native authentication");
  assert.equal(prompts[0].args.reason, "Change the approval mode");
  assert.equal(prompts[0].args.allowDeviceCredential, true);
  const writesAfter = await page.evaluate(() => window.__KOLLAB_DEMO_DIAGNOSTICS__?.writes.length ?? -1);
  assert.equal(writesAfter, writesBefore, "cancellation does not send the approval mode change");
  await page.screenshot({ path: path.join(screenshotDir, "approval-mode-cancelled-390.png"), animations: "disabled" });
  assert.deepEqual(errors, [], `the browser raised errors: ${errors.join("; ")}`);
  await context.close();
  console.log("PASS: cancelled Face ID keeps Approval Mode at Default and sends no change");
} finally {
  await browser?.close();
  if (server.listening) await new Promise((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()));
  });
  if (buildRoot) await rm(buildRoot, { recursive: true, force: true });
}
