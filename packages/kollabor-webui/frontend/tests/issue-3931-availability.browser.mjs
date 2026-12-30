// Empty ACP availability in Add Provider; no engine is needed.
// Run from the frontend: node tests/issue-3931-availability.browser.mjs <screenshot-folder>
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const screenshots = process.argv[2];
const vite = await openVite({
  configLoader: "runner",
  plugins: [{
    name: "empty-availability-3931", enforce: "pre",
    transform(code, id) {
      if (id.includes("issue-3885-harness-install.fixture.tsx")) {
        return code.replace('async () => ({ harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "missing" } })',
          'async () => { globalThis.dispatchEvent(new Event("availability-3931")); return {}; }');
      }
    },
  }],
});
const browser = await launchAcceptanceBrowser();
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => { globalThis.addEventListener("availability-3931", () => { document.documentElement.dataset.availabilityReceived = "yes"; }); });
  await page.goto(`${vite.baseUrl}/tests/acceptance/issue-3885-harness-install.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
  await page.waitForFunction(() => document.documentElement.dataset.availabilityReceived === "yes");
  await page.getByRole("dialog").getByText("Claude Code", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: /^Install / }).count(), 0);
  await mkdir(screenshots, { recursive: true });
  await page.screenshot({ path: path.join(screenshots, "empty-availability.png"), animations: "disabled" });
  console.log("PASS empty availability leaves Add Provider open without Install");
} finally {
  await browser.close();
  await vite.server.close();
}
