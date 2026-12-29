// Usage, from packages/kollabor-webui/frontend:
//   node tests/issue-2053-phone-terminal-mux.browser.mjs <output-folder>
// The proof stages native mux WebSocket frames in Chromium and saves a mobile screenshot.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const outputFolder = path.resolve(
  process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-issue-2053-proof"),
);
const sessionId = "terminal-browser-proof-session";
const command = "echo terminal-mux-proof-2053";
const marker = "terminal-mux-proof-2053";

async function run() {
  await mkdir(outputFolder, { recursive: true });
  const { server, baseUrl } = await openVite({
    optimizeDeps: { entries: ["tests/issue-2053-terminal-mux.fixture.html"] },
  });
  let browser;
  let page;
  const requests = [];
  const pageErrors = [];
  const consoleErrors = [];
  try {
    browser = await launchAcceptanceBrowser();
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true });
    page = await context.newPage();
    page.setDefaultTimeout(10_000);
    page.setDefaultNavigationTimeout(60_000);
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => { if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text()); });
    await page.addInitScript(() => {
      window.__KOLLAB_PHONE_WS__ = true;
      class StagedPhoneMuxWebSocket {
        static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
        static phoneMux = true;
        readyState = 0;
        onopen = null; onmessage = null; onerror = null; onclose = null;
        constructor(url) {
          this.url = String(url);
          this.messages = [];
          this.input = "";
          window.__issue2053MuxMessages = this.messages;
          queueMicrotask(() => { this.readyState = 1; this.onopen?.(new Event("open")); });
        }
        send(raw) {
          const message = JSON.parse(raw);
          this.messages.push(message);
          if (message.type === "open") {
            queueMicrotask(() => {
              this.onmessage?.(new MessageEvent("message", { data: JSON.stringify({ type: "ready", sessionId: "mux-shell" }) }));
              this.onmessage?.(new MessageEvent("message", { data: JSON.stringify({ type: "output", data: "$ " }) }));
            });
          } else if (message.type === "input") {
            this.input += message.data;
            if (message.data.includes("\r")) {
              const echoed = this.input.replace(/\r/g, "\r\n");
              this.input = "";
              queueMicrotask(() => this.onmessage?.(new MessageEvent("message", { data: JSON.stringify({ type: "output", data: `${echoed}${"terminal-mux-proof-2053"}\r\n$ ` }) })));
            }
          }
        }
        close() { this.readyState = 3; this.onclose?.(new CloseEvent("close", { code: 1000 })); }
      }
      window.WebSocket = StagedPhoneMuxWebSocket;
    });
    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.pathname === "/api/config")
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ engine_url: "/engine", token: "proof-token" }) });
      if (!url.pathname.startsWith("/engine/")) return route.continue();
      requests.push({ method: request.method(), path: url.pathname });
      const base = `/engine/sessions/${sessionId}/code`;
      const data = url.pathname === `${base}/settings`
        ? { shell: "/bin/sh" }
        : { count: 0, shell: "/bin/sh", hidden: { secret: [], kollab: [], denied: [] } };
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ success: true, data }) });
    });
    await page.goto(`${baseUrl}/tests/issue-2053-terminal-mux.fixture.html`, { waitUntil: "domcontentloaded" });
    try {
      await until(async () => (await page.locator("[data-terminal-view]").getAttribute("data-status")) === "attached", "TerminalView did not attach to the staged mux socket", 20_000);
    } catch (error) {
      const status = await page.locator("[data-terminal-view]").getAttribute("data-status").catch(() => null);
      throw new Error(`${error.message}; status=${status}; requests=${JSON.stringify(requests)}; page=${pageErrors.join(" | ")}; console=${consoleErrors.join(" | ")}`);
    }
    const terminal = page.locator("[data-terminal-view] .xterm");
    await terminal.waitFor();
    await terminal.click({ position: { x: 24, y: 18 } });
    await page.keyboard.type(command);
    await page.keyboard.press("Enter");
    await until(async () => (await page.locator("[data-terminal-view] .xterm-rows").textContent())?.includes(marker), "TerminalView did not render staged mux output", 20_000);
    const muxMessages = await page.evaluate(() => window.__issue2053MuxMessages ?? []);
    assert.ok(muxMessages.some((message) => message.type === "open"));
    assert.ok(muxMessages.filter((message) => message.type === "input").map((message) => message.data).join("").includes(command));
    assert.ok(requests.every((entry) => !entry.path.includes("/terminal/links/")), "the native mux proof used the polling fallback");
    const normalizedLineEndings = await page.evaluate(() => new Promise((resolve) => {
      const socket = new WebSocket("ws://phone-mux.test");
      socket.onmessage = (event) => resolve(JSON.parse(event.data).data);
      socket.send(JSON.stringify({ type: "input", data: "first\rsecond\r" }));
    }));
    assert.ok(
      normalizedLineEndings.startsWith("first\r\nsecond\r\n"),
      `all carriage returns should be normalized: ${JSON.stringify(normalizedLineEndings)}`,
    );
    assert.deepEqual(pageErrors, []);
    assert.deepEqual(consoleErrors, []);
    await page.screenshot({ path: path.join(outputFolder, "issue-2053-phone-terminal.png"), fullPage: true });
    console.log("PhoneLink terminal mux browser proof passed: staged open, input and output rendered.");
    console.log("Screenshot saved: issue-2053-phone-terminal.png");
  } finally {
    await page?.close().catch(() => {});
    await browser?.close();
    await server.close();
  }
}

run().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
