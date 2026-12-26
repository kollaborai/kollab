// Run from the frontend: node tests/issue-2166-queue-edit.browser-proof.mjs <output folder>
// A synthetic stream stages a running turn and a waiting message without a provider.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./acceptance/chat-store-browser.mjs";

const output = path.resolve(process.argv[2] ?? "queue-edit-proof");
mkdirSync(output, { recursive: true });
const harness = await openChatStoreHarness("issue-2166-queue-edit", { waitForOptimizer: false });
const { page } = harness;
try {
  await publish(page, "input.state", { id: "running", state: "started", turn_id: "turn-1" });
  await publish(page, "turn.state", { turn_id: "turn-1", state: "running", input_ids: ["running"] });
  await publish(page, "input.state", { id: "waiting", state: "queued", turn_id: null });
  await publish(page, "row.upsert", row({ id: "waiting", kind: "input", role: "user", text: "Please check the revised plan." }));
  const edit = page.getByRole("button", { name: "Edit queued message 1" });
  await edit.waitFor({ state: "visible" });
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.screenshot({ path: path.join(output, `queue-edit-${width}.png`), animations: "disabled" });
  }
  const composer = page.getByRole("textbox", { name: "Message input" });
  await composer.fill("Existing draft");
  await edit.click();
  await page.waitForFunction(() => document.querySelector('textarea[aria-label="Message input"]')?.value === "Existing draft\n\nPlease check the revised plan.");
  await page.getByRole("list", { name: "Queued messages" }).getByText("Please check the revised plan.").waitFor({ state: "detached" });
  assert.equal(await composer.evaluate((element) => document.activeElement === element && element.selectionStart === element.value.length), true);
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: queued text appends to the draft and focuses the cursor at the end.");
} finally {
  await harness.close();
}
