// Usage, from packages/kollabor-webui/frontend:
//   node tests/terminal-request-transport-1896-browser-proof.mjs <output-folder>
// The output folder receives a mobile-sized screenshot. If omitted, KOLLAB_BROWSER_ARTIFACT_DIR is used.
// This proof serves the fixture with Vite and mocks /engine requests; it does not start Kollab or an engine.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const outputFolder = path.resolve(
  process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-terminal-request-proof"),
);
const sessionId = "terminal-browser-proof-session";
const linkId = "terminal-browser-proof-link";
const command = "echo terminal-request-proof-1896";
const outputMarker = "terminal-request-proof-1896";

function json(route, body, status = 200) {
  return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

async function run() {
  await mkdir(outputFolder, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  let page;
  const requests = [];
  const websocketUrls = [];
  const pageErrors = [];
  const consoleErrors = [];
  const terminalMessages = [];
  let resolvePoll = null;
  let typedInput = "";
  let outputSequence = 0;

  const enqueue = (message) => {
    if (resolvePoll) {
      const resolve = resolvePoll;
      resolvePoll = null;
      resolve([message]);
    } else {
      terminalMessages.push(message);
    }
  };

  const nextMessages = () => {
    if (terminalMessages.length) return Promise.resolve(terminalMessages.splice(0));
    return new Promise((resolve) => {
      resolvePoll = resolve;
    });
  };

  try {
    browser = await launchAcceptanceBrowser();
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      deviceScaleFactor: 1,
      isMobile: true,
      hasTouch: true,
    });
    page = await context.newPage();
    page.setDefaultTimeout(10_000);
    page.setDefaultNavigationTimeout(60_000);
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
    });
    page.on("websocket", (socket) => {
      if (new URL(socket.url()).pathname.includes("/code/terminal")) websocketUrls.push(socket.url());
    });

    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();
      if (url.pathname === "/api/config") {
        return json(route, { engine_url: "/engine", token: "browser-proof-token" });
      }
      if (!url.pathname.startsWith("/engine/")) return route.continue();

      const headers = request.headers();
      const entry = {
        method,
        path: url.pathname,
        authorization: headers.authorization ?? "",
        body: method === "POST" ? request.postDataJSON() : null,
      };
      requests.push(entry);

      const base = `/engine/sessions/${sessionId}/code`;
      if (method === "GET" && url.pathname === `${base}/settings`) {
        return json(route, { success: true, data: { shell: "/bin/sh" } });
      }
      if (method === "GET" && url.pathname === `${base}/terminal/env`) {
        return json(route, {
          success: true,
          data: { count: 0, shell: "/bin/sh", hidden: { secret: [], kollab: [], denied: [] } },
        });
      }
      if (method === "POST" && url.pathname === `${base}/terminal/links`) {
        return json(route, { success: true, data: { link: linkId } });
      }
      if (method === "POST" && url.pathname === `${base}/terminal/links/${linkId}/messages`) {
        for (const raw of entry.body?.messages ?? []) {
          let message;
          try {
            message = JSON.parse(raw);
          } catch {
            continue;
          }
          if (message.type === "open") {
            enqueue({ type: "ready", sessionId: "proof-shell-session" });
            enqueue({ type: "output", data: "$ ", seq: outputSequence++ });
          } else if (message.type === "input" && typeof message.data === "string") {
            typedInput += message.data;
            if (message.data.includes("\r")) {
              if (typedInput.includes(command)) {
                enqueue({
                  type: "output",
                  data: `${command}\r\n${outputMarker}\r\n$ `,
                  seq: outputSequence++,
                });
              }
              typedInput = "";
            }
          }
        }
        return json(route, { ack: null, messages: [] });
      }
      if (method === "POST" && url.pathname === `${base}/terminal/links/${linkId}/poll`) {
        const messages = await nextMessages();
        return json(route, { ack: outputSequence, messages });
      }
      if (method === "DELETE" && url.pathname === `${base}/terminal/links/${linkId}`) {
        return json(route, { success: true });
      }
      return json(route, { detail: `Unexpected proof request: ${method} ${url.pathname}` }, 404);
    });

    await page.goto(`${baseUrl}/tests/terminal-request-transport-1896.fixture.html`, { waitUntil: "domcontentloaded" });
    await until(
      async () => (await page.locator("[data-terminal-view]").getAttribute("data-status")) === "attached",
      "TerminalView did not attach to the staged session over /engine requests",
      20_000,
    );

    const terminal = page.locator("[data-terminal-view] .xterm");
    await terminal.waitFor();
    await terminal.click({ position: { x: 24, y: 18 } });
    await page.keyboard.type(command);
    await page.keyboard.press("Enter");
    await until(
      async () => (await page.locator("[data-terminal-view] .xterm-rows").textContent())?.includes(outputMarker),
      "TerminalView did not render the staged command output",
      20_000,
    );

    const postedMessages = requests
      .filter((entry) => entry.method === "POST" && entry.path.endsWith("/messages"))
      .flatMap((entry) => entry.body?.messages ?? [])
      .map((raw) => JSON.parse(raw));
    assert.ok(postedMessages.some((message) => message.type === "open"), "the attached session did not open a terminal link");
    const input = postedMessages.filter((message) => message.type === "input").map((message) => message.data).join("");
    assert.ok(input.includes(command) && input.includes("\r"), "the browser did not send the typed command through the request transport");
    assert.ok(requests.some((entry) => entry.method === "POST" && entry.path.endsWith("/poll")), "the browser did not poll for terminal output");
    assert.ok(requests.every((entry) => entry.authorization === "Bearer browser-proof-token"), "an engine request missed the configured bearer token");
    assert.deepEqual(websocketUrls, [], "the proxied terminal opened a terminal WebSocket instead of using requests");
    assert.deepEqual(pageErrors, [], `browser page errors: ${pageErrors.join("; ")}`);
    assert.deepEqual(consoleErrors, [], `browser console errors: ${consoleErrors.join("; ")}`);

    await page.screenshot({ path: path.join(outputFolder, "terminal-request-transport-1896.png"), fullPage: true });
    enqueue({ type: "exit" });
    await until(
      () => requests.some((entry) => entry.method === "DELETE" && entry.path.endsWith(`/terminal/links/${linkId}`)),
      "the terminal did not detach its staged link after the proof",
      5_000,
    );
    console.log("Terminal request transport browser proof passed: attached session, typed command, output rendered, no WebSocket.");
    console.log("Screenshot saved: terminal-request-transport-1896.png");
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
