// Reproduces a remote open finishing after the person picks another chat.
// Run: node tests/issue-1619-remote-open-race.browser.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite, waitForSessionReady } from "./learn-browser-acceptance.mjs";

const timeout = 15_000;
const localSession = {
  session_id: "issue-1619-local",
  name: "Second Chat",
  agent: "coder",
  identity: "local-coder",
  profile: "default",
  workspace: "/learn-demo",
};

async function main() {
  const outputDir = process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-1619-proof");
  fs.mkdirSync(outputDir, { recursive: true });
  const { server, baseUrl } = await openVite();
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  try {
    const fixtures = makeFixtures({ sessions: [localSession] });
    fixtures.network.live = false;
    fixtures.network.local_agent_running = true;
    fixtures.network.networks[0].live = false;
    const view = await openPage(browser, baseUrl, fixtures, { viewport: { width: 1280, height: 900 } });
    try {
      await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      const localRow = view.page.locator('[data-sidebar="sidebar"] button[title*="Second Chat"]');
      await waitForSessionReady(view.page, {
        sidebarTitleIncludes: "Second Chat",
        sessionHeading: "Local Coder",
        sessionName: "Second Chat",
        timeout,
      });

      let releasePoll;
      const pollHeld = new Promise((resolve) => { releasePoll = resolve; });
      let signalPollHeld;
      const pollStarted = new Promise((resolve) => { signalPollHeld = resolve; });
      let sessionReads = 0;
      await view.page.route(/\/sessions$/, async (route) => {
        if (route.request().method() !== "GET") return route.continue();
        sessionReads += 1;
        if (sessionReads === 1) return route.continue();
        signalPollHeld();
        await pollHeld;
        const result = fixtures.session();
        result.network.live = true;
        result.network.networks[0].live = true;
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(result) });
      });

      await view.page.locator('[data-sidebar="sidebar"] button[title="Open Remote Coder on remote-build"]').click();
      let pollTimeout;
      try {
        await Promise.race([
          pollStarted,
          new Promise((_, reject) => {
            pollTimeout = setTimeout(() => reject(new Error("remote wait-path poll did not start")), timeout);
          }),
        ]);
      } finally {
        clearTimeout(pollTimeout);
      }
      await localRow.click();
      await waitForSessionReady(view.page, {
        sidebarTitleIncludes: "Second Chat",
        sessionHeading: "Local Coder",
        sessionName: "Second Chat",
        timeout,
      });

      const releasedPoll = view.page.waitForResponse((response) =>
        response.request().method() === "GET"
        && new URL(response.url()).pathname.endsWith("/sessions"),
      { timeout });
      releasePoll();
      await releasedPoll;
      await view.page.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }));
      await waitForSessionReady(view.page, {
        sidebarTitleIncludes: "Second Chat",
        sessionHeading: "Local Coder",
        sessionName: "Second Chat",
        timeout,
      });
      const activeRows = await view.page.locator('[data-sidebar="sidebar"] button[data-active="true"]').evaluateAll((rows) =>
        rows.map((row) => row.getAttribute("title")),
      );
      assert.ok(activeRows.some((title) => title?.includes("Second Chat")), `wrong active chat: ${activeRows.join(", ")}`);
      await view.page.screenshot({
        path: path.join(outputDir, "issue-1619-newer-chat-stays-selected.png"),
        fullPage: true,
        animations: "disabled",
      });
      assert.deepEqual(view.pageErrors, []);

      fixtures.network.live = false;
      fixtures.network.networks[0].live = false;
      await view.page.unroute(/\/sessions$/);
      let releaseFailure;
      const failureHeld = new Promise((resolve) => { releaseFailure = resolve; });
      let signalFailurePoll;
      const failurePollStarted = new Promise((resolve) => { signalFailurePoll = resolve; });
      let failureReads = 0;
      await view.page.route(/\/sessions$/, async (route) => {
        if (route.request().method() !== "GET") return route.continue();
        failureReads += 1;
        const result = fixtures.session();
        result.network.live = false;
        result.network.networks[0].live = false;
        if (failureReads === 1) {
          return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(result) });
        }
        signalFailurePoll();
        await failureHeld;
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "synthetic remote wait failure" }),
        });
      });

      await view.page.locator('[data-sidebar="sidebar"] button[title="Open Remote Coder on remote-build"]').click();
      let failurePollTimeout;
      try {
        await Promise.race([
          failurePollStarted,
          new Promise((_, reject) => {
            failurePollTimeout = setTimeout(() => reject(new Error("remote failure poll did not start")), timeout);
          }),
        ]);
      } finally {
        clearTimeout(failurePollTimeout);
      }
      await localRow.click();
      await waitForSessionReady(view.page, {
        sidebarTitleIncludes: "Second Chat",
        sessionHeading: "Local Coder",
        sessionName: "Second Chat",
        timeout,
      });
      const failedPoll = view.page.waitForResponse((response) =>
        response.status() === 503 && new URL(response.url()).pathname.endsWith("/sessions"),
      { timeout });
      releaseFailure();
      await failedPoll;
      await view.page.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }));
      const activeAfterFailure = await view.page.locator('[data-sidebar="sidebar"] button[data-active="true"]').evaluateAll((rows) =>
        rows.map((row) => row.getAttribute("title")),
      );
      assert.ok(activeAfterFailure.some((title) => title?.includes("Second Chat")));
      assert.equal(await view.page.getByText("synthetic remote wait failure", { exact: true }).count(), 0);
      console.log("Issue 1619 remote-open race browser proof passed; screenshot: issue-1619-newer-chat-stays-selected.png");
    } finally {
      await view.context.close();
    }
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
