// Run after `npm ci`: npm run test:e2e:chat-follow [-- <screenshot folder>]
// #2035: a reply that grows past the bottom of the chat keeps its newest line above the composer.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish, row } from "./chat-store-browser.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const LAST_LINE = "Newest line of the growing reply.";
const PARAGRAPHS = 60;
const sizes = [
  { width: 390, height: 844, mobile: true },
  { width: 820, height: 1180, mobile: true },
  { width: 1280, height: 900, mobile: false },
];

const firstSize = sizes[0];
const harness = await openChatStoreHarness("chat-follow-2035", {
  search: "harness",
  viewport: { width: firstSize.width, height: firstSize.height },
  isMobile: firstSize.mobile,
  hasTouch: firstSize.mobile,
  readyTimeoutMs: 120_000,
  navigationTimeoutMs: 120_000,
});
let { page, pageErrors } = harness;
try {
  for (const [sizeIndex, size] of sizes.entries()) {
    if (sizeIndex > 0) {
      ({ page, pageErrors } = await harness.newPage({
        search: "harness",
        viewport: { width: size.width, height: size.height },
        isMobile: size.mobile,
        hasTouch: size.mobile,
        readyTimeoutMs: 120_000,
        navigationTimeoutMs: 120_000,
      }));
    }
    // Start in an existing conversation: the top-anchor path only activates after a prior turn.
    await publish(page, "row.upsert", row({
      id: "input-prior-2035", kind: "input", role: "user", text: "Earlier question.", turnId: "turn-prior-2035",
    }));
    await publish(page, "row.upsert", row({
      id: "reply-prior-2035", kind: "reply", role: "assistant", text: "Earlier answer.", turnId: "turn-prior-2035",
    }));
    // A run starts: the user's message, then a reply that streams in one paragraph at a time.
    await publish(page, "row.upsert", row({
      id: "input-2035", kind: "input", role: "user", text: "Run this app locally.", turnId: "turn-2035", status: "running",
    }));
    await publish(page, "input.state", { id: "input-2035", state: "started", turn_id: "turn-2035" });
    await publish(page, "turn.state", { turn_id: "turn-2035", state: "running", input_ids: ["input-2035"] });
    await publish(page, "row.upsert", row({
      id: "reply-2035", kind: "reply", role: "assistant", text: "The reply starts here.", turnId: "turn-2035", status: "running",
    }));
    for (let index = 1; index <= PARAGRAPHS; index += 1) {
      await publish(page, "row.append", { id: "reply-2035", part: 0, text: `\n\nStreamed paragraph ${index}.` });
      await page.waitForTimeout(20);
    }
    await publish(page, "row.append", { id: "reply-2035", part: 0, text: `\n\n${LAST_LINE}` });
    await page.getByText(LAST_LINE, { exact: true }).waitFor({ state: "attached" });
    await page.waitForTimeout(600);

    const geometry = await page.evaluate((lastLine) => {
      const target = [...document.querySelectorAll("p")].find((node) => node.textContent.trim() === lastLine);
      const dock = document.querySelector('[data-slot="aui_composer-dock"]');
      const viewport = document.querySelector('[data-slot="aui_thread-viewport"]');
      return {
        textBottom: target.getBoundingClientRect().bottom,
        dockTop: dock.getBoundingClientRect().top,
        overflows: viewport.scrollHeight > viewport.clientHeight,
      };
    }, LAST_LINE);
    if (outputDir) {
      fs.mkdirSync(outputDir, { recursive: true });
      await page.screenshot({ path: path.join(outputDir, `chat-follow-2035-${size.width}.png`), animations: "disabled" });
    }
    console.log(`Chat follow ${size.width}x${size.height}: ${JSON.stringify(geometry)}`);
    assert.equal(geometry.overflows, true, `the reply fits the chat at ${size.width}px, so it proves nothing`);
    assert.ok(
      geometry.textBottom <= geometry.dockTop + 1,
      `the newest line sits under the composer at ${size.width}px (line bottom ${geometry.textBottom}, composer top ${geometry.dockTop})`,
    );
    assert.deepEqual(pageErrors, []);
  }
} finally {
  await harness.close();
}
console.log("PASS: a growing reply keeps its newest line above the composer at 390, 820 and 1280 px.");
