// Run from the frontend: node tests/thread-approval-3355.browser.mjs <output folder>
// Stages a pending permission on a phone-sized scratch chat and proves the composer keeps the next message
// locally queued until the approval is answered, without a model or a second agent.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { openChatStoreHarness, publish } from "./acceptance/chat-store-browser.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-2176"));
fs.mkdirSync(outputDir, { recursive: true });
const harness = await openChatStoreHarness("thread-pending-approval-2176", {
  search: "pending-approval", readyTimeoutMs: 90_000, navigationTimeoutMs: 90_000,
});
const { page } = harness;
try {
  await page.setViewportSize({ width: 390, height: 844 });
  await publish(page, "row.upsert", {
    id: "approval-2176", seq: 1, kind: "prompt", role: "system", turn_id: "turn-1", status: "open",
    parts: [{ type: "prompt", prompt_id: "permission-2176", data: {
      tool_id: "shell-2176", request_id: "parent-2176", permission_id: "permission-2176",
      tool_type: "terminal", command: "./publish", risk_reason: "Default risk for tool type 'terminal'", source: "acp", parked: false,
    } }],
    created_at: "2026-12-08T00:00:00Z",
  });
  await page.locator('[data-permission-card="permission-2176"]')
    .getByText("Permission required: Run · ./publish").waitFor();
  await page.waitForFunction(() => !document.querySelector('[data-slot="pending-approval-dock"]'));
  await page.screenshot({ path: path.join(outputDir, "approval-card-3355.png"), animations: "disabled" });
  await page.getByRole("textbox", { name: "Message input" }).fill("Please check this after approval.");
  await page.getByRole("button", { name: "Send message" }).click();
  await page.getByText("Answer the approval first, or tap Deny and Send.").waitFor();
  await page.getByRole("region", { name: "Pending approval" }).waitFor();
  assert.equal(await page.evaluate(() => window.chatHarness.requests.filter((request) =>
    request.path === "/sessions/s1/inputs" && request.method === "POST").length), 0,
  "a message typed during a pending approval stays out of the active turn");
  await page.screenshot({ path: path.join(outputDir, "approval-queued-3355.png"), animations: "disabled" });
  await page.getByRole("button", { name: "Deny and Send" }).click();
  await page.waitForFunction(() => window.chatHarness.permissionResponses.length === 1);
  await publish(page, "row.upsert", {
    id: "approval-2176", seq: 1, kind: "prompt", role: "system", turn_id: "turn-1", status: "complete",
    parts: [{ type: "prompt", prompt_id: "permission-2176", data: {
      tool_id: "shell-2176", request_id: "parent-2176", permission_id: "permission-2176",
      tool_name: "terminal", source: "acp", parked: false, resolution: { type: "permission_denied" },
    } }],
    created_at: "2026-12-08T00:00:00Z",
  });
  await page.waitForFunction(() => window.chatHarness.requests.some((request) =>
    request.path === "/sessions/s1/inputs" && request.method === "POST" &&
    request.body?.text === "Please check this after approval."));
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: the 390 px approval stays pinned; Deny and Send answers it before posting the queued message.");
} finally {
  await harness.close();
}
