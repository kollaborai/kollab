// Run: node tests/issue-3526-stopped-reply.mjs [screenshot folder]
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./acceptance/chat-store-browser.mjs";

const output = process.argv[2];
for (const width of [1440, 820, 390]) {
  const harness = await openChatStoreHarness("failed-turn-label-2043", {
    search: "harness", viewport: { width, height: 844 }, waitForComposer: false, readyTimeoutMs: 120_000,
  });
  const { page } = harness;
  try {
    for (const [id, status, text] of [
      ["stopped", "cancelled", ""],
      ["complete", "completed", ""],
      ["running", "running", ""],
      ["answered", "cancelled", "Some text"],
    ]) {
      await publish(page, "row.upsert", row({ id, kind: "reply", role: "assistant", text, turnId: `turn-${id}`, status }));
    }
    const stopped = page.locator('[data-chat-row-id="stopped"]');
    await stopped.waitFor();
    assert.equal(await stopped.getByText("Stopped before the agent answered.").count(), 1, "cancelled empty reply shows stopped notice");
    assert.equal(await stopped.getByText("The model sent an empty reply.").count(), 0);
    assert.equal(await page.locator('[data-chat-row-id="complete"]').getByText("The model sent an empty reply.").count(), 1);
    assert.equal(await page.locator('[data-chat-row-id="running"] [data-slot="aui_empty-reply-notice"]').count(), 0);
    assert.equal(await page.locator('[data-chat-row-id="answered"] [data-slot="aui_empty-reply-notice"]').count(), 0);
    if (output) {
      fs.mkdirSync(output, { recursive: true });
      await page.screenshot({ path: path.join(output, `stopped-reply-3526-${width}.png`), animations: "disabled" });
    }
    assert.deepEqual(harness.pageErrors, []);
    console.log(`PASS: stopped, completed, running, and answered replies at ${width}px`);
  } finally {
    await harness.close();
  }
}
