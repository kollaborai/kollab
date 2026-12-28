// Run from the frontend: node tests/issue-3653-touch-focus.browser-proof.mjs <output folder>
// Focus in a text field opens the on-screen keyboard over the chat. A chat that opens on a touch screen takes no focus; with a mouse one can type at once (#3653).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openChatStoreHarness } from "./acceptance/chat-store-browser.mjs";

const output = path.resolve(process.argv[2] ?? "touch-focus-proof");
mkdirSync(output, { recursive: true });
const wait = { readyTimeoutMs: 120_000, navigationTimeoutMs: 120_000 };
const focused = (page) => page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? null);

for (const [name, options, expected] of [
  ["phone-390", { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, null],
  ["tablet-820", { viewport: { width: 820, height: 1180 }, hasTouch: true, isMobile: true }, null],
  ["computer-1280", { viewport: { width: 1280, height: 800 } }, "Message input"],
]) {
  const { page, close } = await openChatStoreHarness("live-pending-input", { ...wait, colorScheme: "dark", ...options });
  try {
    const box = page.getByRole("textbox", { name: "Message input" });
    await box.waitFor();
    await page.evaluate(() => document.documentElement.classList.add("dark"));
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(output, `chat-opened-${name}.png`), animations: "disabled" });
    assert.equal(await focused(page), expected, `focus after the chat opened, ${name}`);
    if (options.hasTouch) {
      await box.tap();
      assert.equal(await focused(page), "Message input", `focus after a touch on the message box, ${name}`);
      await page.screenshot({ path: path.join(output, `message-box-touched-${name}.png`), animations: "disabled" });
    }
  } finally {
    await close();
  }
}
console.log("issue-3653-touch-focus browser proof: PASS");
