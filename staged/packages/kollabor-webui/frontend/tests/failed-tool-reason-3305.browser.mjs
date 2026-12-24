// Run from the frontend: node tests/failed-tool-reason-3305.browser.mjs <output folder>
// Publishes failed tool rows into the real chat store and captures the opened error card without a model provider.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { openChatStoreHarness, publish } from "./acceptance/chat-store-browser.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-3305-failed-tool"));
fs.mkdirSync(outputDir, { recursive: true });

const filledReason = "No such file: /workspace/missing.txt";
const longReason = [
  "Tool could not read /workspace/missing.txt.",
  ...Array.from({ length: 12 }, (_, index) =>
    `Diagnostic detail ${index + 1}: the requested path was not present in the active workspace.`,
  ),
].join("\n");

const harness = await openChatStoreHarness("turn-settle", {
  search: "harness",
  readyTimeoutMs: 90_000,
  navigationTimeoutMs: 90_000,
});
const { page } = harness;

async function stageFailedTool(targetPage, id, result) {
  const toolCallId = `tool-${id}`;
  await publish(targetPage, "row.upsert", {
    id,
    seq: 1,
    kind: "tool",
    role: "assistant",
    turn_id: id,
    status: "failed",
    parts: [{
      type: "tool-call",
      tool_call_id: toolCallId,
      tool_name: "read_file",
      args: { path: "/workspace/missing.txt" },
      result,
      is_error: true,
    }],
    created_at: "2026-12-24T00:00:00.000Z",
  });
  return targetPage.locator(`[data-chat-tool-call-id="${toolCallId}"]`);
}

try {
  await page.setViewportSize({ width: 1280, height: 900 });
  const filledCard = await stageFailedTool(page, "failed-tool-filled-3305", `[read_file] ${filledReason}`);
  await filledCard.waitFor({ state: "visible" });
  const filledTrigger = filledCard.locator('[data-slot="tool-fallback-trigger"]');
  assert.equal(
    (await filledCard.locator('[data-slot="tool-fallback-trigger-error"]').textContent())?.trim(),
    filledReason,
  );
  await filledTrigger.click();
  const filledResult = filledCard.locator('[data-slot="tool-fallback-result"]');
  await filledResult.waitFor({ state: "visible" });
  assert.match(await filledResult.innerText(), new RegExp(`Error:\\s*${filledReason.replace(/[.*+?^${}()|[\\]\\]/g, "\\$&")}`));
  await page.screenshot({
    path: path.join(outputDir, "failed-tool-reason-3305-filled-desktop.png"),
    animations: "disabled",
    fullPage: true,
  });

  const emptyCard = await stageFailedTool(page, "failed-tool-empty-3305", "");
  await emptyCard.waitFor({ state: "visible" });
  assert.equal(
    (await emptyCard.locator('[data-slot="tool-fallback-trigger-error"]').textContent())?.trim(),
    "Tool call failed",
  );
  await emptyCard.locator('[data-slot="tool-fallback-trigger"]').click();
  assert.equal(await emptyCard.locator('[data-slot="tool-fallback-result"]').count(), 0);

  const phone = await harness.newPage({
    search: "harness",
    viewport: { width: 390, height: 844 },
    readyTimeoutMs: 90_000,
    navigationTimeoutMs: 90_000,
  });
  const longCard = await stageFailedTool(phone.page, "failed-tool-long-3305", `[read_file] ${longReason}`);
  await longCard.waitFor({ state: "visible" });
  await longCard.locator('[data-slot="tool-fallback-trigger"]').click();
  const longResult = longCard.locator('[data-slot="tool-fallback-result"]');
  await longResult.waitFor({ state: "visible" });
  assert.match(await longResult.innerText(), /Diagnostic detail 12:/);
  assert.ok(
    await phone.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "a long failed tool result must not create horizontal page overflow",
  );
  await phone.page.screenshot({
    path: path.join(outputDir, "failed-tool-reason-3305-long-phone.png"),
    animations: "disabled",
    fullPage: true,
  });
  assert.deepEqual(harness.pageErrors, []);
  assert.deepEqual(phone.pageErrors, []);
  console.log("PASS: failed tool rows show their reason, omit an empty result box, and keep a long opened error within the phone viewport.");
} finally {
  await harness.close();
}
