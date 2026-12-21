// Run after `npm run build`: node tests/acceptance/issue-1468-plugin-tag-stream.browser.mjs [output-dir]
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  openChatStoreHarness,
  publish,
  row,
} from "./chat-store-browser.mjs";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "../..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const outputDir = process.argv[2]
  ? path.resolve(process.argv[2], "ui-proof")
  : process.env.KOLLAB_BROWSER_ARTIFACT_DIR
    ? path.resolve(process.env.KOLLAB_BROWSER_ARTIFACT_DIR)
    : path.join(repoRoot, "docs/screenshots");
const captures = [
  { width: 1440, height: 820 },
  { width: 820, height: 1000 },
  { width: 390, height: 844 },
];
const consoleErrors = [];

for (const { width, height } of captures) {
  const harness = await openChatStoreHarness("issue-1468-plugin-tag-stream", { viewport: { width, height } });
  const { page } = harness;
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(`${width}px: ${message.text()}`);
  });
  try {
    await publish(page, "row.upsert", row({
      id: "plugin-tag-reply",
      kind: "reply",
      role: "assistant",
      text: "Rendered plugin result: <card>streamed content",
      turnId: "plugin-tag-turn",
      status: "running",
    }));
    await publish(page, "row.append", { id: "plugin-tag-reply", part: 0, text: "</card>" });
    await publish(page, "row.upsert", row({
      id: "following-plain-reply",
      kind: "reply",
      role: "assistant",
      text: "Following plain assistant message.",
      turnId: "plugin-tag-turn",
    }));

    const card = page.locator("[data-issue-1468-plugin-card]");
    await card.getByText("Card: streamed content", { exact: true }).waitFor();
    await page.getByText("Following plain assistant message.", { exact: true }).waitFor();

    const dimensions = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    assert.ok(
      dimensions.scrollWidth <= dimensions.clientWidth,
      `chat overflows horizontally at ${width}px (${dimensions.scrollWidth}px content)`,
    );

    fs.mkdirSync(outputDir, { recursive: true });
    const screenshot = `issue-1468-plugin-tag-stream-${width}.png`;
    await page.screenshot({ path: path.join(outputDir, screenshot), fullPage: true });
    console.log(`PASS: ${width}px plugin tag rendered with following message; screenshot ${screenshot}`);
  } finally {
    assert.deepEqual(harness.pageErrors, [], `${width}px page errors`);
    await harness.close();
  }
}

assert.deepEqual(consoleErrors, [], "browser console errors");
console.log("PASS: streamed plugin tag, following plain message, responsive fit, and browser error checks.");
