// Run after `npm ci`: npm run test:e2e:failed-turn-label [-- <screenshot folder>]
// #2043: "Send was not confirmed" belongs to a send that never reached the daemon, not to a message whose turn failed.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./chat-store-browser.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const SEND_FAILURE = '[data-slot="aui_user-send-failure"]';
const TURN_FAILURE = '[data-slot="aui_user-turn-failure"]';

async function shoot(page, name) {
  if (!outputDir) return;
  fs.mkdirSync(outputDir, { recursive: true });
  await page.screenshot({ path: path.join(outputDir, `failed-turn-label-2043-${name}.png`), animations: "disabled" });
}

const harness = await openChatStoreHarness("failed-turn-label-2043", {
  search: "harness",
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
});
const { page } = harness;
try {
  // The daemon has the message and the turn failed: the row arrives on the stream with a failed outcome.
  await publish(page, "row.upsert", row({
    id: "input-2043", kind: "input", role: "user", text: "Run this app locally.", turnId: "turn-2043", status: "failed",
  }));
  await publish(page, "input.state", { id: "input-2043", state: "ended", turn_id: "turn-2043", outcome: "failed" });
  await publish(page, "turn.state", { turn_id: "turn-2043", state: "ended", input_ids: ["input-2043"] });
  await page.locator('[data-role="user"]', { hasText: "Run this app locally." }).waitFor();
  await page.locator(`${SEND_FAILURE}, ${TURN_FAILURE}`).first().waitFor();
  assert.equal(await page.locator(SEND_FAILURE).count(), 0, "a message the daemon has is not labelled as an unconfirmed send");
  await page.locator(TURN_FAILURE).waitFor();
  const turnNote = (await page.locator(TURN_FAILURE).innerText()).trim();
  assert.equal(turnNote, "The agent hit an error on this message.");
  assert.doesNotMatch(turnNote, /retry|duplicate/i, "the note does not tell the reader to resend a message the daemon has");
  await shoot(page, "turn-failed");

  // A send the daemon never accepted keeps the retry advice.
  await page.getByRole("textbox", { name: "Message input" }).fill("explicit rejection");
  await page.getByRole("button", { name: "Send message" }).click();
  await page.locator(SEND_FAILURE).waitFor();
  assert.match(await page.locator(SEND_FAILURE).innerText(), /Send was not confirmed/);
  assert.equal(await page.locator(TURN_FAILURE).count(), 1, "the rejected send adds no turn-failure note");
  await shoot(page, "send-failed");
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: a failed turn and an unconfirmed send show different notes.");
} finally {
  await harness.close();
}
