// Run after npm run build: node tests/tool-group-3900-browser-proof.mjs <output folder>
// Publishes a completed mixed group into the real chat store; saves both themes at 1440, 820, and 390px.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openChatStoreHarness, publish } from "./acceptance/chat-store-browser.mjs";

const verifyOnly = process.argv.includes("--verify-only");
const outputArg = process.argv.slice(2).find((argument) => argument !== "--verify-only");
const output = path.resolve(outputArg ?? "tool-group-3900-proof");
if (!verifyOnly) mkdirSync(output, { recursive: true });
const harness = await openChatStoreHarness("turn-settle", { search: "harness", viewport: { width: 1280, height: 900 }, readyTimeoutMs: 90000, navigationTimeoutMs: 90000 });
try {
  const { page } = harness;
  await publish(page, "row.upsert", {
    id: "tool-group-3900", seq: 1, kind: "tool", role: "assistant", turn_id: "turn-3900", status: "complete",
    parts: Array.from({ length: 11 }, (_, i) => ({
      type: "tool-call", tool_call_id: `tool-3900-${i}`, tool_name: "read_file", args: { path: `file-${i}.txt` },
      result: i === 10 ? "File not found" : "Read complete", is_error: i === 10,
    })), created_at: "2026-12-24T00:00:00.000Z",
  });
  const group = page.locator('[data-slot="tool-group-trigger"]').first();
  await group.waitFor();
  const expectedBackground = { dark: "oklch(0.145 0 0)", light: "oklch(1 0 0)" };
  const assertTheme = async (theme) => {
    const background = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--background").trim());
    assert.equal(background, expectedBackground[theme], `${theme} theme CSS must load in the capture`);
  };
  const setTheme = async (theme) => page.evaluate((mode) => {
    document.documentElement.classList.toggle("dark", mode === "dark");
  }, theme);
  const viewports = [
    { name: "1440", width: 1440, height: 900 },
    { name: "820", width: 820, height: 900 },
    { name: "390", width: 390, height: 844 },
  ];
  assert.deepEqual(
    viewports.map(({ width }) => width),
    [1440, 820, 390],
    "tool-group captures must cover desktop, tablet, and phone widths",
  );
  await setTheme("dark");
  await assertTheme("dark");
  assert.match(await group.innerText(), /10 steps/);
  assert.match(await group.innerText(), /1 failed/);
  assert.equal(await group.locator(".text-chart-2").count(), 1);
  for (const theme of ["dark", "light"]) {
    await setTheme(theme);
    await assertTheme(theme);
    for (const viewport of viewports) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await group.evaluate((element) => element.scrollIntoView({ block: "center", inline: "nearest" }));
      for (const [label, count] of [["success", "10 steps"], ["failure", "1 failed"]]) {
        const bounds = await group.getByText(count).boundingBox();
        assert.ok(
          bounds && bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= viewport.width && bounds.y + bounds.height <= viewport.height,
          `${theme} ${label} count is outside the ${viewport.width}px screenshot viewport`,
        );
      }
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `horizontal overflow at ${viewport.width}px`);
      if (!verifyOnly) {
        await page.evaluate(async () => {
          await document.fonts.ready;
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        });
        await page.screenshot({
          path: path.join(output, `tool-group-3900-${theme}-${viewport.name}.png`),
          animations: "disabled",
        });
      }
    }
  }
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: mixed group shows separate success and failure counts at 1440, 820, and 390px in both themes.");
} finally {
  await harness.close();
}
