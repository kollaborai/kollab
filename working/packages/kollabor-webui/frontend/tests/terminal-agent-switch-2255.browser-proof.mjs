// Usage, from packages/kollabor-webui/frontend:
//   node tests/terminal-agent-switch-2255.browser-proof.mjs <output-folder>
// Add --no-screenshot to run the full browser assertions without writing a screenshot.
// The fixture mounts the real TerminalView and stages engine responses and terminal sockets in Chromium.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const noScreenshot = process.argv.includes("--no-screenshot");
const outputArg = process.argv.slice(2).find((arg) => !arg.startsWith("--"));
const outputFolder = noScreenshot
  ? null
  : path.resolve(
      outputArg ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-terminal-agent-switch-2255"),
    );

async function run() {
  if (outputFolder) await mkdir(outputFolder, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  let page;
  const requests = [];
  const pageErrors = [];
  const consoleErrors = [];

  try {
    browser = await launchAcceptanceBrowser();
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    page = await context.newPage();
    page.setDefaultTimeout(10_000);
    page.setDefaultNavigationTimeout(60_000);
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
    });

    await page.addInitScript(() => {
      const sockets = [];
      const opens = [];
      const clientMessages = [];
      const shellCounts = new Map();
      const shells = new Map();

      class StagedTerminalWebSocket {
        static CONNECTING = 0;
        static OPEN = 1;
        static CLOSING = 2;
        static CLOSED = 3;

        readyState = StagedTerminalWebSocket.CONNECTING;
        onopen = null;
        onmessage = null;
        onerror = null;
        onclose = null;

        constructor(url) {
          this.url = String(url);
          this.engineSessionId = decodeURIComponent(
            new URL(this.url).pathname.match(/\/sessions\/([^/]+)\/code\/terminal$/)?.[1] ?? "unknown",
          );
          this.shellId = null;
          sockets.push(this);
          queueMicrotask(() => {
            if (this.readyState !== StagedTerminalWebSocket.CONNECTING) return;
            this.readyState = StagedTerminalWebSocket.OPEN;
            this.onopen?.(new Event("open"));
          });
        }

        send(raw) {
          const message = JSON.parse(raw);
          clientMessages.push({ engineSessionId: this.engineSessionId, shellId: this.shellId, message });
          if (message.type !== "open") return;

          let shell = message.sessionId ? shells.get(message.sessionId) : null;
          if (!shell) {
            const number = (shellCounts.get(this.engineSessionId) ?? 0) + 1;
            shellCounts.set(this.engineSessionId, number);
            shell = { id: `${this.engineSessionId}-pty-${number}`, nextSeq: 0 };
            shells.set(shell.id, shell);
          }
          this.shellId = shell.id;
          opens.push({
            engineSessionId: this.engineSessionId,
            requestedSessionId: message.sessionId ?? null,
            cursor: message.cursor ?? null,
            shellId: shell.id,
          });

          queueMicrotask(() => {
            if (this.readyState !== StagedTerminalWebSocket.OPEN) return;
            this.deliver({ type: "ready", sessionId: shell.id });
            const resumed = Boolean(message.sessionId);
            this.deliver({
              type: "output",
              data: `${shell.id}-${resumed ? "reconnected" : "started"}\r\n$ `,
              seq: shell.nextSeq++,
            });
          });
        }

        deliver(message) {
          if (this.readyState !== StagedTerminalWebSocket.OPEN) return;
          this.onmessage?.(new MessageEvent("message", { data: JSON.stringify(message) }));
        }

        close(code = 1000) {
          if (this.readyState >= StagedTerminalWebSocket.CLOSING) return;
          this.readyState = StagedTerminalWebSocket.CLOSED;
          this.onclose?.(new CloseEvent("close", { code }));
        }
      }

      window.WebSocket = StagedTerminalWebSocket;
      window.__terminalAgentSwitchProof = {
        opens,
        clientMessages,
        emit(shellId, data) {
          const shell = shells.get(shellId);
          const socket = [...sockets].reverse().find((candidate) =>
            candidate.shellId === shellId && candidate.readyState === StagedTerminalWebSocket.OPEN,
          );
          if (!shell || !socket) return false;
          socket.deliver({ type: "output", data, seq: shell.nextSeq++ });
          return true;
        },
        drop(shellId) {
          const socket = [...sockets].reverse().find((candidate) =>
            candidate.shellId === shellId && candidate.readyState === StagedTerminalWebSocket.OPEN,
          );
          if (!socket) return false;
          socket.readyState = StagedTerminalWebSocket.CLOSED;
          socket.onclose?.(new CloseEvent("close", { code: 1001, reason: "staged disconnect" }));
          return true;
        },
      };
    });

    await page.route("**/*", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.pathname === "/api/config") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ engine_url: baseUrl, token: "terminal-agent-switch-proof-token" }),
        });
      }
      const match = url.pathname.match(/^\/sessions\/([^/]+)\/code\/(settings|terminal\/env)$/);
      if (match) {
        const sessionId = decodeURIComponent(match[1]);
        const resource = match[2];
        requests.push({ method: request.method(), sessionId, resource });
        const data = resource === "settings"
          ? { shell: "/bin/sh" }
          : { count: 0, shell: "/bin/sh", hidden: { secret: [], kollab: [], denied: [] } };
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ success: true, data }),
        });
      }
      return route.continue();
    });

    await page.goto(`${baseUrl}/tests/terminal-agent-switch-2255.fixture.html`, { waitUntil: "domcontentloaded" });
    const agentAView = page.locator('[data-agent="agent-a"] [data-terminal-view]');
    await until(
      async () => (await agentAView.getAttribute("data-status")) === "attached",
      "Agent A's first staged terminal did not attach",
    );
    await until(
      async () => (await agentAView.locator(".xterm-rows").allTextContents()).join("\n").includes("agent-a-pty-1-started"),
      "Agent A's first staged shell output did not render",
    );

    await page.getByRole("button", { name: "New terminal", exact: true }).click();
    await until(async () => (await agentAView.getByRole("tab").count()) === 2, "Agent A's second terminal tab did not appear");
    const agentAOpens = await until(
      async () => {
        const opens = await page.evaluate(() => window.__terminalAgentSwitchProof.opens);
        const forAgentA = opens.filter((open) => open.engineSessionId === "agent-a");
        return forAgentA.length === 2 ? forAgentA : null;
      },
      "Agent A's two terminal shells did not open",
    );
    const secondTabShell = agentAOpens[1].shellId;
    await page.getByRole("tab", { name: /Terminal 2/ }).click();
    await until(
      async () => (await agentAView.locator('[role="tab"]').nth(1).getAttribute("aria-selected")) === "true",
      "Agent A's second terminal tab did not become active",
    );
    await until(
      async () => (await agentAView.locator(".xterm-rows").allTextContents()).join("\n").includes(`${secondTabShell}-started`),
      "Agent A's second staged shell output did not render",
    );

    await page.getByRole("button", { name: "Agent B", exact: true }).click();
    const agentBView = page.locator('[data-agent="agent-b"] [data-terminal-view]');
    await until(
      async () => (await agentBView.getAttribute("data-status")) === "attached",
      "Agent B's staged terminal did not attach",
    );
    await until(
      async () => (await agentBView.locator(".xterm-rows").allTextContents()).join("\n").includes("agent-b-pty-1-started"),
      "Agent B's staged shell output did not render",
    );
    const agentBOpens = await page.evaluate(() =>
      window.__terminalAgentSwitchProof.opens.filter((open) => open.engineSessionId === "agent-b"),
    );
    assert.equal(agentBOpens.length, 1, "Agent B should have an independent terminal shell");
    assert.notEqual(agentBOpens[0].shellId, secondTabShell, "Agent B must not reuse Agent A's shell");
    assert.equal(await agentBView.getByRole("tab").count(), 1, "Agent B should start with its own single tab");

    assert.equal(
      await page.evaluate((shellId) => window.__terminalAgentSwitchProof.emit(shellId, `${shellId}-hidden-output\r\n`), secondTabShell),
      true,
      "the hidden Agent A shell should continue producing output",
    );
    assert.equal(
      await page.evaluate((shellId) => window.__terminalAgentSwitchProof.drop(shellId), secondTabShell),
      true,
      "the staged Agent A socket should drop to exercise reconnect",
    );
    const resumedOpen = await until(
      async () => {
        const opens = await page.evaluate(() => window.__terminalAgentSwitchProof.opens);
        return opens.find((open) =>
          open.engineSessionId === "agent-a" &&
          open.requestedSessionId === secondTabShell &&
          open.cursor === 2,
        );
      },
      "Agent A did not reconnect its existing shell from the saved output cursor",
      10_000,
    );
    assert.equal(resumedOpen.shellId, secondTabShell);

    await page.getByRole("button", { name: "Agent A", exact: true }).click();
    const restoredAView = page.locator('[data-agent="agent-a"] [data-terminal-view]');
    await until(
      async () => (await restoredAView.getAttribute("data-status")) === "attached",
      "Agent A's terminal view did not reattach after switching back",
    );
    assert.equal(await restoredAView.getByRole("tab").count(), 2, "Agent A's two tabs should be restored");
    assert.equal(
      await restoredAView.locator('[role="tab"]').nth(1).getAttribute("aria-selected"),
      "true",
      "Agent A's previously active tab should be restored",
    );
    await until(
      async () => {
        const text = (await restoredAView.locator(".xterm-rows").allTextContents()).join("\n");
        return text.includes(`${secondTabShell}-started`) &&
          text.includes(`${secondTabShell}-hidden-output`) &&
          text.includes(`${secondTabShell}-reconnected`);
      },
      "Agent A's saved shell output and reconnect output did not return",
    );

    const closeMessages = await page.evaluate(() =>
      window.__terminalAgentSwitchProof.clientMessages.filter((entry) => entry.message.type === "close"),
    );
    assert.deepEqual(closeMessages, [], "switching agents should not explicitly close either shell");
    assert.ok(requests.some((request) => request.sessionId === "agent-a" && request.resource === "terminal/env"));
    assert.ok(requests.some((request) => request.sessionId === "agent-b" && request.resource === "terminal/env"));
    assert.deepEqual(pageErrors, [], `browser page errors: ${pageErrors.join("; ")}`);
    assert.deepEqual(consoleErrors, [], `browser console errors: ${consoleErrors.join("; ")}`);

    if (outputFolder) {
      await page.screenshot({ path: path.join(outputFolder, "terminal-agent-switch-2255.png"), fullPage: true });
      console.log("Screenshot saved: terminal-agent-switch-2255.png");
    }
    console.log("Terminal agent-switch browser proof passed: A→B→A restored both tabs, the active shell, and replayed output after reconnect.");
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
