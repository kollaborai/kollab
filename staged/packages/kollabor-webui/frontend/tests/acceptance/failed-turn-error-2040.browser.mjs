// #2040: one engine failure belongs in the failed turn's row.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./chat-store-browser.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;

async function shoot(page) {
  if (!outputDir) return;
  fs.mkdirSync(outputDir, { recursive: true });
  await page.screenshot({
    path: path.join(outputDir, "failed-turn-error-2040.png"),
    animations: "disabled",
  });
}

const harness = await openChatStoreHarness("failed-turn-label-2043", {
  search: "harness",
  navigationTimeoutMs: 120_000,
  readyTimeoutMs: 60_000,
});
const { page } = harness;
try {
  // The input was accepted; the error event is followed by turn_complete.
  // These are the rows produced by the ordered error and turn_complete events:
  // the accepted input ends, and the failed reply owns the explanation.
  await publish(page, "row.upsert", row({
    id: "input-2040",
    kind: "input",
    role: "user",
    text: "Run the requested task.",
    turnId: "turn-2040",
    status: "failed",
  }));
  await publish(page, "row.upsert", row({
    id: "reply-2040",
    kind: "reply",
    role: "assistant",
    text: "The engine could not finish this turn.",
    turnId: "turn-2040",
    status: "failed",
  }));

  const user = page.locator('[data-role="user"]', { hasText: "Run the requested task." });
  await user.waitFor();
  assert.equal(await user.locator('[data-slot="aui_user-send-failure"]').count(), 0,
    "an accepted input is not labelled as an unconfirmed send");
  await page.locator('[data-slot="aui_assistant-message-root"]').first().waitFor();
  await shoot(page);
  const reply = page.locator('[data-slot="aui_assistant-message-root"]').first();
  assert.match(await reply.innerText(), /The engine could not finish this turn\./,
    "the failure reason appears in the failed turn's reply row");
  assert.doesNotMatch(await reply.innerText(), /An error occurred/,
    "the generic assistant error is replaced by its reason");
  assert.equal(await page.locator('[data-role="system"]', { hasText: "The engine could not finish this turn." }).count(), 0,
    "the failure is not repeated as a separate system row");
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: an accepted failed turn shows one reason in its reply row.");
} finally {
  await harness.close();
}
