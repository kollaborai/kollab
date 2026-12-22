// Run after `npm ci`: node tests/acceptance/empty-reply-2745.browser.mjs [screenshot folder]
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./chat-store-browser.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;

const harness = await openChatStoreHarness("failed-turn-label-2043", {
  search: "harness",
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
  waitForComposer: false,
});
const { page } = harness;
try {
  await publish(page, "row.upsert", row({
    id: "reply-2745",
    kind: "reply",
    role: "assistant",
    text: "",
    turnId: "turn-2745",
  }));

  const reply = page.locator('[data-slot="aui_assistant-message-root"][data-chat-row-id="reply-2745"]');
  await reply.waitFor();
  assert.equal(await reply.getByText("The model sent an empty reply.").count(), 1,
    "an empty assistant reply has a visible notice");
  await reply.getByRole("button", { name: "Copy" }).waitFor();
  await reply.getByRole("button", { name: "More" }).waitFor();

  if (outputDir) {
    fs.mkdirSync(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "empty-reply-2745.png"), animations: "disabled" });
  }
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: an empty reply is visible and retains Copy and More actions.");
} finally {
  await harness.close();
}
