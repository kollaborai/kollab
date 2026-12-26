// Builds the store app in temporary storage, pairs it with the scratch PhoneLink host, then checks the packaged chat UI.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileSource = path.join(repoRoot, "desktop/mobile");
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "kollab-store-connected-2559-"));
const screenshotDir = path.resolve(
  process.argv[2] ?? fs.mkdtempSync(path.join(os.tmpdir(), "kollab-store-connected-2559-shots-")),
);
const storeRoot = path.join(scratch, "store");
const origin = "https://kollabor.ai"; // answered here by the relay of this check, never by the real one
const freePort = () => new Promise((resolve, reject) => {
  const probe = net.createServer();
  probe.once("error", reject);
  probe.listen(0, "127.0.0.1", () => {
    const address = probe.address();
    if (!address || typeof address === "string") {
      probe.close();
      reject(new Error("Could not allocate a PhoneLink harness port."));
      return;
    }
    probe.close((error) => error ? reject(error) : resolve(address.port));
  });
});

const relayPort = await freePort();
let controlPort = await freePort();
while (controlPort === relayPort) controlPort = await freePort();
let deadPort = await freePort(); // nobody listens here: a relay that cannot be reached (#2173)
while (deadPort === relayPort || deadPort === controlPort) deadPort = await freePort();
const storeBuild = spawnSync(
  process.execPath,
  [path.join(frontendRoot, "scripts/build-store.mjs")],
  {
    cwd: frontendRoot,
    env: { ...process.env, KOLLAB_STORE_OUT: storeRoot },
    stdio: "inherit",
  },
);
if (storeBuild.error) throw storeBuild.error;
assert.equal(storeBuild.status, 0, `PhoneLink store proof build failed (${storeBuild.status})`);
for (const name of ["index.html", "app.js", "invite.js"])
  fs.copyFileSync(path.join(mobileSource, name), path.join(storeRoot, name));

const importPaths = [
  "",
  ...["ai", "tui", "events", "config", "agent", "plugins", "engine"].map((name) => `packages/kollabor-${name}/src`),
  "packages/kollabor-webui/src",
];
const projectPython = path.join(
  repoRoot,
  process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python",
);
const python = process.env.PYTHON || (fs.existsSync(projectPython) ? projectPython : "python");
const harness = spawn(
  python,
  [
    "tests/live/phonelink_store_harness_2559.py",
    path.join(storeRoot, "dist/phonelink"),
    String(relayPort),
    String(controlPort),
    path.join(scratch, "host"),
  ],
  {
    cwd: repoRoot,
    env: {
      ...process.env,
      HOME: scratch,
      KOLLAB_NO_KEYRING: "1",
      KOLLAB_PHONELINK_ORIGIN: origin,
      KOLLAB_TEST_LOADER_DIR: storeRoot,
      KOLLAB_TEST_TERMINAL_AGENT: "1",
      PYTHONPATH: importPaths.map((entry) => path.join(repoRoot, entry)).join(path.delimiter),
    },
    stdio: ["ignore", "pipe", "inherit"],
  },
);

let harnessOutput = "";
let harnessReady = false;
const ready = new Promise((resolve, reject) => {
  // The wait ends on the harness's "ready" line or its exit; this is only a hang guard. Importing the
  // repo packages takes over 30 s on a busy machine, so the guard allows two minutes.
  const timer = setTimeout(() => reject(new Error(`PhoneLink harness did not start: ${harnessOutput}`)), 120_000);
  harness.stdout.on("data", (chunk) => {
    harnessOutput += String(chunk);
    if (!harnessReady && harnessOutput.includes("ready")) {
      harnessReady = true;
      clearTimeout(timer);
      resolve();
    }
  });
  harness.once("error", (error) => {
    clearTimeout(timer);
    reject(error);
  });
  harness.once("exit", (code) => {
    if (!harnessReady) {
      clearTimeout(timer);
      reject(new Error(`PhoneLink harness exited before ready (${code}): ${harnessOutput}`));
    }
  });
});

const control = async (method, route) => {
  const response = await fetch(`http://127.0.0.1:${controlPort}${route}`, { method });
  const body = await response.json();
  assert.ok(response.ok, `${method} ${route} failed (${response.status}): ${JSON.stringify(body)}`);
  return body;
};

let browser;
try {
  await ready;
  await fs.promises.mkdir(screenshotDir, { recursive: true });
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: [
      "--disable-features=LocalNetworkAccessChecks,PrivateNetworkAccessChecks,BlockInsecurePrivateNetworkRequests",
      ...(process.platform === "linux" ? ["--no-sandbox"] : []),
    ],
  });

  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    colorScheme: "dark",
  });
  try {
    const page = await context.newPage();
    const pageErrors = [];
    const appAssetResponses = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") pageErrors.push(message.text());
    });
    page.on("response", (response) => {
      const pathname = new URL(response.url()).pathname;
      if (pathname.endsWith("/phone-app.js") || pathname.endsWith("/phone-app.css")) {
        appAssetResponses.push({ path: pathname, status: response.status() });
      }
    });
    await page.route(`${origin}/**`, async (route) => {
      const url = new URL(route.request().url());
      const response = await fetch(`http://127.0.0.1:${relayPort}${url.pathname}${url.search}`);
      const headers = Object.fromEntries(response.headers);
      if (headers["content-security-policy"])
        headers["content-security-policy"] = headers["content-security-policy"].replace(
          "connect-src 'self'",
          `connect-src 'self' ws://127.0.0.1:${relayPort} ws://127.0.0.1:${deadPort}`,
        );
      await route.fulfill({
        status: response.status,
        headers,
        body: Buffer.from(await response.arrayBuffer()),
      });
    });
    await context.addInitScript(({ port, dead }) => {
      const Native = window.WebSocket;
      window.WebSocket = class extends Native {
        constructor(url, protocols) {
          super(String(url).replace("wss://kollabor.ai", `ws://127.0.0.1:${window.__relayDown ? dead : port}`), protocols);
          window.__phoneSocket = this;
        }
        // The relay's list of who is there, without the computer while a check says so (#2173).
        set onmessage(handler) {
          super.onmessage = (event) => {
            const frame = JSON.parse(event.data);
            handler(window.__computerGone && frame.type === "peers" ? { data: JSON.stringify({ ...frame, peers: [] }) } : event);
          };
        }
      };
    }, { port: relayPort, dead: deadPort });

    const offer = await control("POST", "/offer");
    await page.goto(`${origin}/relay/v1/phone/#${offer.fragment}`, { waitUntil: "load" });
    await page.getByText("Your Computer's Fingerprint").waitFor({ timeout: 30_000 }).catch(async (error) => {
      const body = await page.locator("body").innerText().catch(() => "");
      const phoneStatus = await control("GET", "/status").catch(() => ({}));
      throw new Error(
        `${error.message}; url=${page.url()}; body=${JSON.stringify(body.slice(0, 2_000))}; ` +
        `status=${JSON.stringify(phoneStatus)}; errors=${JSON.stringify(pageErrors)}`,
      );
    });
    const pairingScreen = await page.locator("main").innerText();
    assert.ok(pairingScreen.includes(offer.fingerprint), "the store loader showed the paired computer fingerprint");
    assert.match(pairingScreen, /[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}/, "the store loader showed a pairing code");

    // The connection drops while the phone waits for approval. The phone reconnects without a tap (#3330).
    for (const size of [{ width: 820, height: 1180 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(size);
      await page.evaluate(() => window.__phoneSocket.close());
      await page.getByText("Reconnecting to your computer…").waitFor({ timeout: 30_000 });
      await page.screenshot({ path: path.join(screenshotDir, `phonelink-pairing-dropped-3330-${size.width}.png`) });
      await page.getByText("Your Computer's Fingerprint").waitFor({ timeout: 60_000 });
      assert.ok((await page.locator("main").innerText()).includes(offer.fingerprint), "the same computer came back");
      await page.screenshot({ path: path.join(screenshotDir, `phonelink-pairing-back-3330-${size.width}.png`) });
    }

    await control("POST", "/approve");
    await page.locator("#root > *").first().waitFor({ timeout: 60_000 }).catch(async (error) => {
      const metrics = await control("GET", "/metrics").catch(() => ({}));
      throw new Error(
        `${error.message}; page=${JSON.stringify((await page.locator("body").innerText()).slice(0, 2_000))}; ` +
        `root=${JSON.stringify((await page.locator("#root").innerHTML()).slice(0, 2_000))}; ` +
        `metrics=${JSON.stringify(metrics)}; errors=${JSON.stringify(pageErrors)}`,
      );
    });

    // The computer's only agent was started in the terminal. A new phone opens its chat by itself (#3369).
    const threadViewport = page.locator('[data-slot="aui_thread-viewport"]');
    await threadViewport.waitFor({ state: "visible", timeout: 60_000 }).catch(async (error) => {
      await page.screenshot({ path: path.join(screenshotDir, "phonelink-store-connected-2559-failed.png") });
      throw error;
    });
    assert.equal(await page.getByRole("dialog").count(), 0, "a dialog covers the chat");
    assert.equal(
      await page.getByText("Welcome to Kollab", { exact: true }).count(),
      0,
      "the first-run setup guide opened on the new phone",
    );
    await page.getByText("synthetic-history-219", { exact: false }).waitFor({ state: "visible", timeout: 30_000 });
    const composer = page.getByRole("textbox", { name: "Message input" });
    await composer.waitFor({ state: "visible", timeout: 30_000 });

    const state = await page.evaluate(() => {
      const root = document.querySelector("#root");
      const shell = document.querySelector("#kollab-phone-shell");
      const thread = document.querySelector('[data-slot="aui_thread-viewport"]');
      const composer = document.querySelector('textarea[aria-label="Message input"]');
      return {
        rootChildren: root?.childElementCount ?? 0,
        rootHidden: root?.hidden ?? true,
        rootText: root?.innerText.trim().slice(0, 1_000) ?? "",
        shellText: shell?.innerText.trim() ?? "",
        shellChildren: shell?.childElementCount ?? 0,
        historyVisible: Boolean(thread && thread.getBoundingClientRect().width > 0 && thread.getBoundingClientRect().height > 0),
        composerVisible: Boolean(composer && composer.getBoundingClientRect().width > 0 && composer.getBoundingClientRect().height > 0),
        chatColumnWidth: thread?.getBoundingClientRect().width ?? 0,
        viewportWidth: window.innerWidth,
      };
    });
    assert.equal(state.viewportWidth, 390, "connected proof runs at the required phone width");
    assert.ok(state.rootChildren > 0 && !state.rootHidden, `store app root did not render: ${JSON.stringify(state)}`);
    assert.ok(state.historyVisible, `chat history is not visible: ${JSON.stringify(state)}`);
    assert.ok(state.composerVisible, `chat composer is not visible: ${JSON.stringify(state)}`);
    assert.ok(state.chatColumnWidth > 300, `chat column is too narrow: ${JSON.stringify(state)}`);
    assert.equal(state.shellChildren, 0, `loader screen remained after app render: ${state.shellText}`);
    assert.doesNotMatch(`${state.rootText}\n${state.shellText}`, /did not render|could not start/i);
    assert.deepEqual(pageErrors, [], `store app raised a browser error: ${pageErrors.join("; ")}`);
    const metrics = await control("GET", "/metrics");
    assert.ok(metrics.phone_sessions > 0, "the store app connected to the scratch PhoneLink host");
    assert.ok(metrics.chat_stream_starts.length > 0, "the rendered history came from the fake computer");
    assert.deepEqual(
      appAssetResponses.map(({ path: assetPath, status }) => [path.basename(assetPath), status]),
      [["phone-app.css", 200], ["phone-app.js", 200]],
      "the built store loader fetched its packaged app assets",
    );

    await page.screenshot({
      path: path.join(screenshotDir, "phonelink-store-connected-2559-390.png"),
      animations: "disabled",
    });
    await page.setViewportSize({ width: 820, height: 1180 });
    await threadViewport.waitFor({ state: "visible" });
    await composer.waitFor({ state: "visible" });
    await page.screenshot({
      path: path.join(screenshotDir, "phonelink-store-connected-2559-820.png"),
      animations: "disabled",
    });
    // The connection goes while the chat is open (#2173). A line says what is missing, the chat stays, and the line goes by itself.
    await page.setViewportSize({ width: 390, height: 844 });
    const line = page.locator(".kollab-phone-banner-message");
    const lineSays = async (text, name) => {
      await line.getByText(text, { exact: true }).waitFor({ timeout: 60_000 });
      assert.ok(await page.getByText("synthetic-history-219", { exact: false }).isVisible(), `the chat is gone behind: ${text}`);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `too wide: ${text}`);
      const layout = await page.waitForFunction(() => {
        const composer = document.querySelector('textarea[aria-label="Message input"]');
        const banner = document.querySelector(".kollab-phone-banner");
        const visible = composer?.getBoundingClientRect().height > 0 && banner?.getBoundingClientRect().height > 0;
        if (!visible || !composer || !banner) return false;
        const box = composer.getBoundingClientRect();
        const bar = banner.getBoundingClientRect();
        return { box: { y: box.y, height: box.height }, bar: { y: bar.y } };
      }, null, { timeout: 60_000 });
      const { box, bar } = await layout.jsonValue();
      assert.ok(box.y + box.height <= bar.y, `the line covers the message box: ${JSON.stringify({ box, bar })}`);
      await page.screenshot({ path: path.join(screenshotDir, `phonelink-connection-2173-${name}-390.png`), animations: "disabled" });
    };
    await page.evaluate(() => { window.__relayDown = true; window.__phoneSocket.close(); });
    await lineSays("Can't reach kollabor.ai. Trying again…", "relay");
    assert.equal(await page.getByRole("link", { name: "See Status" }).getAttribute("href"), "https://kollaborai.github.io/status/");
    await page.evaluate(() => { window.__relayDown = false; window.__computerGone = true; });
    await lineSays("Your computer is offline or asleep.", "computer");
    assert.equal(await page.getByRole("link", { name: "See Status" }).count(), 0, "the status page says nothing about this computer");
    await context.setOffline(true);
    await lineSays("No internet on this phone.", "phone");
    await page.evaluate(() => { window.__computerGone = false; });
    await context.setOffline(false);
    await line.waitFor({ state: "detached", timeout: 60_000 });
    assert.ok(await composer.isVisible(), "the chat is back");
    console.log("PASS the line names the relay, the computer and the phone, and goes away with the connection.");
    console.log(
      `PASS connected store phone app rendered history and composer at ${state.viewportWidth}px; ` +
      `chat column ${Math.round(state.chatColumnWidth)}px wide.`,
    );
  } finally {
    await context.close();
  }
} finally {
  await browser?.close();
  if (harness.exitCode === null) {
    harness.kill("SIGTERM");
    await new Promise((resolve) => harness.once("exit", resolve));
  }
  fs.rmSync(scratch, { recursive: true, force: true });
}
