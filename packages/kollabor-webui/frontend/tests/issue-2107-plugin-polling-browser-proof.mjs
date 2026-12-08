// Browser proof for #2107: useRemote polling pauses in a hidden page and resumes when visible.
//
// Switches:
//   node tests/issue-2107-plugin-polling-browser-proof.mjs [output-folder]
//     output-folder  where the artifacts go (default: <tmpdir>/kollab-issue-2107-plugin-polling)
//   CHROME_PATH=/path/to/chromium  optional; without it Playwright's registry install is used
//
// Artifacts: issue-2107-plugin-polling.png (poll counts across visibility changes) and result.json.
// Uses the real useRemote hook in a local Vite fixture and stages browser visibility changes.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2107-plugin-polling"));
await fs.mkdir(outputDir, { recursive: true });

async function stageVisibility(page, visibilityState) {
  await page.evaluate((nextState) => {
    Object.defineProperty(document, "hidden", { configurable: true, value: nextState === "hidden" });
    Object.defineProperty(document, "visibilityState", { configurable: true, value: nextState });
    document.dispatchEvent(new Event("visibilitychange"));
  }, visibilityState);
}

const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 900, height: 520 }, deviceScaleFactor: 1 });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.clock.install();
  await page.goto(`${baseUrl}/tests/acceptance/issue-2107-plugin-polling.html`, { waitUntil: "domcontentloaded" });
  await until(
    async () => (await page.evaluate(() => window.__issue2107PollCalls?.length ?? 0)) >= 1,
    "the real useRemote hook did not make its initial API request",
    10_000,
  );
  await page.clock.runFor(1_500);
  await until(
    async () => (await page.evaluate(() => window.__issue2107PollCalls.length)) >= 2,
    "useRemote did not poll while the page was visible",
    10_000,
  );
  const callsBeforeHidden = await page.evaluate(() => window.__issue2107PollCalls.length);
  assert.ok(callsBeforeHidden >= 2, "useRemote must poll while the page is visible");

  await stageVisibility(page, "hidden");
  const hiddenState = await page.evaluate(() => document.hidden && document.visibilityState === "hidden");
  assert.equal(hiddenState, true, "Chromium must stage a real hidden page visibility state");
  await page.clock.runFor(3_000);
  const callsAfterHidden = await page.evaluate(() => window.__issue2107PollCalls.length);
  assert.equal(callsAfterHidden, callsBeforeHidden, "useRemote must not poll during the hidden interval");

  await stageVisibility(page, "visible");
  await until(
    async () => (await page.evaluate(() => window.__issue2107PollCalls.length)) > callsAfterHidden,
    "useRemote did not refresh when the page became visible",
    10_000,
  );
  const callsAfterVisible = await page.evaluate(() => window.__issue2107PollCalls.length);
  await page.clock.runFor(1_500);
  await until(
    async () => (await page.evaluate(() => window.__issue2107PollCalls.length)) > callsAfterVisible,
    "periodic polling did not resume after the page became visible",
    10_000,
  );
  const callsAfterVisibleInterval = await page.evaluate(() => window.__issue2107PollCalls.length);
  assert.ok(callsAfterVisibleInterval > callsAfterVisible, "periodic polling must resume while visible");

  const result = await page.evaluate((counts) => {
    const observations = window.__issue2107PollCalls;
    const events = window.__issue2107VisibilityEvents;
    const labels = {
      "before-hidden": counts.beforeHidden,
      "after-hidden": counts.afterHidden,
      "after-visible": counts.afterVisible,
      "after-visible-interval": counts.afterVisibleInterval,
    };
    for (const [id, value] of Object.entries(labels)) {
      const target = document.getElementById(id);
      if (target) target.textContent = String(value);
    }
    const status = document.getElementById("proof-status");
    if (status) status.textContent = "PASS — polling paused while hidden and resumed while visible.";
    return { observations, visibilityEvents: events };
  }, {
    beforeHidden: callsBeforeHidden,
    afterHidden: callsAfterHidden,
    afterVisible: callsAfterVisible,
    afterVisibleInterval: callsAfterVisibleInterval,
  });

  assert.deepEqual(pageErrors, [], "the fixture page must not throw");
  assert.ok(result.visibilityEvents.includes("hidden"), "the fixture must observe the hidden visibility event");
  assert.ok(result.visibilityEvents.includes("visible"), "the fixture must observe the visible visibility event");
  assert.ok(result.observations.every((call) => !call.hidden), "the API stub must receive no hidden-page requests");

  await fs.writeFile(
    path.join(outputDir, "result.json"),
    `${JSON.stringify({ issue: 2107, counts: {
      beforeHidden: callsBeforeHidden,
      afterHidden: callsAfterHidden,
      afterVisible: callsAfterVisible,
      afterVisibleInterval: callsAfterVisibleInterval,
    }, ...result }, null, 2)}\n`,
  );
  await page.locator("#root > main").screenshot({ path: path.join(outputDir, "issue-2107-plugin-polling.png") });
  console.log(`PASS: #2107 polling pauses while hidden and resumes while visible (${outputDir})`);
} finally {
  if (browser) await browser.close();
  await server.close();
}
