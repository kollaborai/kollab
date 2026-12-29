// Usage, from packages/kollabor-webui/frontend:
//   node tests/terminal-websocket-proxy-2073.browser-proof.mjs <output-folder>
// The proof stages a remote /engine WebSocket in Chromium and saves the rendered terminal.
// HTTP and WebSocket engine traffic are intercepted; it does not start Kollab or an engine.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const outputFolder = path.resolve(
  process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-terminal-websocket-proof"),
);
const engineOrigin = "http://terminal-engine.invalid";
const websocketOrigin = "ws://terminal-engine.invalid";
const engineUrl = `${engineOrigin}/engine`;
const sessionId = "terminal-browser-proof-session";
const terminalPath = `/engine/sessions/${sessionId}/code/terminal`;
const command = "echo terminal-websocket-proof-2073";
const outputMarker = "terminal-websocket-proof-2073";
const corsHeaders = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
  "access-control-allow-headers": "authorization, content-type",
};

function json(route, body, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    headers: corsHeaders,
    body: JSON.stringify(body),
  });
}

async function run() {
  await mkdir(outputFolder, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  let page;
  const httpRequests = [];
  const websocketUrls = [];
  const websocketMessages = [];
  const pageErrors = [];
  const consoleErrors = [];
  const requestFailures = [];
  let typedInput = "";
  let outputSequence = 0;

  try {
    browser = await launchAcceptanceBrowser();
    page = await browser.newPage({ viewport: { width: 1120, height: 760 } });
    page.setDefaultTimeout(10_000);
    page.setDefaultNavigationTimeout(60_000);
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
    });
    page.on("requestfailed", (request) => requestFailures.push(`${request.method()} ${request.url()}: ${request.failure()?.errorText ?? "failed"}`));
    await page.routeWebSocket(
      (url) => url.origin === websocketOrigin && url.pathname === terminalPath,
      (socket) => {
        websocketUrls.push(`${websocketOrigin}${terminalPath}`);
        socket.onMessage((raw) => {
          const message = JSON.parse(typeof raw === "string" ? raw : raw.toString("utf8"));
          websocketMessages.push(message);
          if (message.type === "open") {
            socket.send(JSON.stringify({ type: "ready", sessionId: "proof-shell-session" }));
            socket.send(JSON.stringify({ type: "output", data: "$ ", seq: outputSequence++ }));
          } else if (message.type === "input" && typeof message.data === "string") {
            typedInput += message.data;
            if (message.data.includes("\r")) {
              if (typedInput.includes(command)) {
                socket.send(
                  JSON.stringify({
                    type: "output",
                    data: `${command}\r\n${outputMarker}\r\n$ `,
                    seq: outputSequence++,
                  }),
                );
              }
              typedInput = "";
            }
          }
        });
      },
    );

    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.pathname === "/api/config") {
        return json(route, { engine_url: engineUrl, token: "browser-proof-token" });
      }
      if (url.origin !== engineOrigin) return route.continue();

      const method = request.method();
      if (method === "OPTIONS") {
        return route.fulfill({ status: 204, headers: corsHeaders });
      }
      httpRequests.push({ method, path: url.pathname });
      const codeBase = `/engine/sessions/${sessionId}/code`;
      if (method === "GET" && url.pathname === `${codeBase}/settings`) {
        return json(route, { success: true, data: { shell: "/bin/sh" } });
      }
      if (method === "GET" && url.pathname === `${codeBase}/terminal/env`) {
        return json(route, {
          success: true,
          data: { count: 0, shell: "/bin/sh", hidden: { secret: [], kollab: [], denied: [] } },
        });
      }
      return json(route, { detail: `Unexpected proof request: ${method} ${url.pathname}` }, 404);
    });

    await page.goto(`${baseUrl}/tests/terminal-request-transport-1896.fixture.html`, { waitUntil: "domcontentloaded" });
    const terminalView = page.locator("[data-terminal-view]");
    try {
      await until(
        async () => (await terminalView.count()) > 0 && (await terminalView.getAttribute("data-status")) === "attached",
        "TerminalView did not attach over the staged remote /engine WebSocket",
        20_000,
      );
    } catch (error) {
      throw new Error(
        `${error instanceof Error ? error.message : error}\n` +
          `page errors: ${pageErrors.join("; ")}\nconsole errors: ${consoleErrors.join("; ")}\n` +
          `request failures: ${requestFailures.join("; ")}\nroot: ${(await page.locator("#root").innerHTML()).slice(0, 500)}`,
      );
    }

    const terminal = page.locator("[data-terminal-view] .xterm");
    await terminal.waitFor();
    await terminal.click({ position: { x: 24, y: 18 } });
    await page.keyboard.type(command);
    await page.keyboard.press("Enter");
    await until(
      async () => (await page.locator("[data-terminal-view] .xterm-rows").textContent())?.includes(outputMarker),
      "TerminalView did not render output received over the staged remote WebSocket",
      20_000,
    );

    assert.equal(websocketUrls.length, 1, "the terminal did not open exactly one remote /engine WebSocket");
    assert.equal(websocketUrls[0], `${websocketOrigin}${terminalPath}`);
    assert.equal(websocketMessages[0]?.type, "auth", "the terminal did not authenticate over the WebSocket");
    assert.equal(websocketMessages[0]?.token, "browser-proof-token");
    assert.ok(websocketMessages.some((message) => message.type === "open"), "the terminal did not open a shell session");
    const input = websocketMessages.filter((message) => message.type === "input").map((message) => message.data).join("");
    assert.ok(input.includes(command) && input.includes("\r"), "the browser did not send the typed command over WebSocket");
    assert.deepEqual(
      httpRequests.filter((entry) => entry.path.includes("/terminal/links")),
      [],
      "the remote terminal fell back to HTTP link requests or polling",
    );
    assert.deepEqual(pageErrors, [], `browser page errors: ${pageErrors.join("; ")}`);
    assert.deepEqual(consoleErrors, [], `browser console errors: ${consoleErrors.join("; ")}`);

    await page.screenshot({ path: path.join(outputFolder, "terminal-websocket-proxy-2073.png"), fullPage: true });
    console.log("Remote terminal WebSocket browser proof passed: /engine connected, command output rendered, no HTTP polling.");
    console.log("Screenshot saved: terminal-websocket-proxy-2073.png");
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
