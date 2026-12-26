// Run with:
//   node tests/issue-2098-mobile-reachability.browser-proof.mjs <screenshot-directory>
// Opens the native mobile shell directly from disk; no Kollab or web server is started.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "test-results/issue-2098"));
const indexUrl = pathToFileURL(path.join(repoRoot, "desktop/mobile/index.html")).href;
const invite = "https://relay.example/relay/v1/phone/#v=1&id=" + "a".repeat(32) + "&room=" + "b".repeat(64) + "&host=" + "c".repeat(64) + "&expires=" + (Math.floor(Date.now() / 1000) + 300);

await mkdir(screenshotDir, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH ?? "/usr/bin/chromium",
  headless: true,
  args: ["--no-sandbox", "--allow-file-access-from-files", "--disable-web-security"],
});
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  await page.addInitScript(() => {
    localStorage.setItem("kollab.phone.ai-consent", "1"); // agreed before, so the link screen opens (#3380)
    window.__phoneLinkProbeAborted = false;
    window.fetch = (_url, init) => new Promise((_resolve, reject) => {
      init.signal.addEventListener("abort", () => {
        window.__phoneLinkProbeAborted = true;
        reject(new DOMException("Aborted", "AbortError"));
      });
    });
  });
  await page.goto(indexUrl);
  await page.getByRole("button", { name: "Pair a Computer" }).click();
  await page.getByRole("button", { name: "Paste Link Instead" }).click();
  await page.getByRole("textbox", { name: "PhoneLink link" }).fill(invite);
  await page.getByRole("button", { name: "Link This Phone" }).click();
  await page.getByRole("button", { name: "Cancel" }).waitFor();
  await page.screenshot({ path: path.join(screenshotDir, "issue-2098-mobile-cancel.png"), fullPage: true });
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByRole("button", { name: "Link This Phone" }).waitFor();
  assert.equal(await page.evaluate(() => window.__phoneLinkProbeAborted), true);
  await page.screenshot({ path: path.join(screenshotDir, "issue-2098-mobile-relink.png"), fullPage: true });
  console.log("PhoneLink cancel and relink screens saved; canceled fetch was aborted.");
} finally {
  await browser.close();
}
