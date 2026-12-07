// Run with: node tests/issue-2103-chat-row-cache-browser-proof.mjs <output folder>
// Stages one settled assistant row, then six input.state / turn.state pairs.
// The default output folder is dist/issue-2103-chat-row-cache-proof.

import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  openChatStoreHarness,
  publish,
  row,
  waitForHarnessValue,
} from "./acceptance/chat-store-browser.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/issue-2103-chat-row-cache-proof"),
);
await mkdir(outputDir, { recursive: true });

const harness = await openChatStoreHarness("turn-settle", {
  search: "harness&cache-proof",
  navigationTimeoutMs: 120_000,
  readyTimeoutMs: 120_000,
  viewport: { width: 1280, height: 800 },
});
const { page } = harness;
try {
  await page.waitForFunction(() => window.chatHarness.cacheSaves >= 1);
  const savesBeforeSettledRow = await page.evaluate(() => window.chatHarness.cacheSaves);
  await publish(page, "row.upsert", row({
    id: "cache-proof-settled-reply",
    kind: "reply",
    role: "assistant",
    text: "The settled row stays cached while stream state changes.",
  }));
  await waitForHarnessValue(page, "assistant", "The settled row stays cached while stream state changes.");
  await page.waitForFunction(
    (count) => window.chatHarness.cacheSaves > count,
    savesBeforeSettledRow,
  );
  await page.getByText("The settled row stays cached while stream state changes.", { exact: true }).first()
    .waitFor({ state: "visible" });

  const savesBeforeStateEvents = await page.evaluate(() => window.chatHarness.cacheSaves);
  const stateEvents = [];
  const inputStateEventCount = 6;
  const turnStateEventCount = 6;
  for (let index = 0; index < inputStateEventCount; index += 1) {
    const inputId = `cache-proof-input-${index}`;
    const turnId = `cache-proof-turn-${index}`;
    stateEvents.push(
      { type: "input.state", data: { id: inputId, state: "started", turn_id: turnId } },
      { type: "turn.state", data: { turn_id: turnId, state: "running", input_ids: [inputId] } },
    );
  }
  await page.evaluate((events) => {
    for (const event of events) window.chatHarness.publish(event.type, event.data);
  }, stateEvents);
  await waitForHarnessValue(page, "running", "running");

  const savesAfterStateEvents = await page.evaluate(() => window.chatHarness.cacheSaves);
  assert.equal(stateEvents.length, 12);
  assert.equal(
    savesAfterStateEvents,
    savesBeforeStateEvents,
    "input.state and turn.state events do not save unchanged settled rows",
  );
  const additionalCacheSaves = savesAfterStateEvents - savesBeforeStateEvents;

  await page.evaluate(({ eventCount, inputStateEvents, turnStateEvents, cacheSaves, additionalSaves }) => {
    const panel = document.createElement("section");
    panel.id = "issue-2103-cache-proof";
    panel.setAttribute("aria-label", "Chat row cache write proof");
    panel.style.cssText = [
      "position:fixed", "right:16px", "top:16px", "z-index:9999", "width:300px", "padding:16px",
      "background:#fff", "color:#171717", "border:1px solid #777", "font:14px/1.5 system-ui,sans-serif",
    ].join(";");
    panel.innerHTML = "<strong>Chat row cache proof</strong>";
    const metrics = [
      `Cache save calls before state events: ${cacheSaves}`,
      `input.state events: ${inputStateEvents}`,
      `turn.state events: ${turnStateEvents}`,
      `Additional cache saves: ${additionalSaves}`,
      `Prior per-event path: ${eventCount} saves`,
    ];
    const list = document.createElement("ul");
    list.style.margin = "8px 0 0";
    list.style.paddingLeft = "20px";
    for (const metric of metrics) {
      const item = document.createElement("li");
      item.textContent = metric;
      list.append(item);
    }
    panel.append(list);
    document.body.append(panel);
  }, {
    eventCount: stateEvents.length,
    inputStateEvents: inputStateEventCount,
    turnStateEvents: turnStateEventCount,
    cacheSaves: savesBeforeStateEvents,
    additionalSaves: additionalCacheSaves,
  });

  const screenshot = path.join(outputDir, "issue-2103-chat-row-cache-state-events.png");
  await page.screenshot({ path: screenshot, fullPage: true, animations: "disabled" });
  assert.deepEqual(harness.pageErrors, []);
  console.log(
    `PASS: 12 stream state events caused 0 additional cache saves; screenshot: ${path.basename(screenshot)}`,
  );
} finally {
  await harness.close();
}
