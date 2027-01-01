// Empty and confirmed-missing ACP availability in Add Provider; no engine is needed.
// Run from the frontend: node tests/issue-3931-availability.browser.mjs <screenshot-folder>
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = process.argv[2];
assert.ok(screenshotDir, "pass a screenshot folder");
const output = path.resolve(screenshotDir);
const sizes = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "820", width: 820, height: 900 },
  { name: "390", width: 390, height: 844 },
];
const themes = ["dark", "light"];
const missing = { harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "unknown" } };
const rechecked = { harnesses: { "claude-code": "available", "codex-cli": "available", opencode: "unknown" } };
const emptyResponses = [{}, {}, {}];
const missingResponses = [{}, missing, rechecked];
const fixtureApi = `  listAcpAvailability: async () => ({ harnesses: { "claude-code": "missing", "codex-cli": "available", opencode: "missing" } }),
  installAcpAdapter: async () => ({ success: true }),`;
const proofApi = `  listAcpAvailability: async () => {
    const state = globalThis.__issue3931Availability;
    const index = state.calls++;
    const result = state.installs > 0 ? state.responses.at(-1) : state.responses[Math.min(index, state.responses.length - 2)];
    if (state.installs > 0) state.installRechecks += 1;
    await Promise.resolve();
    state.completed += 1;
    return result;
  },
  installAcpAdapter: async () => {
    globalThis.__issue3931Availability.installs += 1;
    return { success: true };
  },`;

const vite = await openVite({
  configLoader: "runner",
  plugins: [{
    name: "availability-proof-3931",
    enforce: "pre",
    transform(code, id) {
      if (!id.includes("issue-3885-harness-install.fixture.tsx")) return;
      if (!code.includes(fixtureApi)) throw new Error("issue-3885 availability fixture changed; update the #3931 proof transform");
      return code.replace(fixtureApi, proofApi);
    },
  }],
});
const browser = await launchAcceptanceBrowser();

await mkdir(output, { recursive: true });
try {
  for (const size of sizes) {
    for (const theme of themes) {
      const pageErrors = [];
      const emptyPage = await browser.newPage({ viewport: { width: size.width, height: size.height } });
      emptyPage.on("pageerror", (error) => pageErrors.push(error.message));
      await emptyPage.addInitScript((responses) => {
        globalThis.__issue3931Availability = { calls: 0, completed: 0, installs: 0, installRechecks: 0, responses };
      }, emptyResponses);
      await emptyPage.goto(`${vite.baseUrl}/tests/acceptance/issue-3885-harness-install.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
      await emptyPage.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await emptyPage.waitForFunction(() => globalThis.__issue3931Availability.completed >= 3);
      const emptyDialog = emptyPage.getByRole("dialog");
      assert.equal(await emptyDialog.isVisible(), true, `${size.name}px ${theme}: empty availability keeps Add Provider open`);
      assert.equal(await emptyDialog.getByRole("button", { name: /^Install / }).count(), 0, `${size.name}px ${theme}: empty availability never offers Install`);
      await emptyPage.screenshot({ path: path.join(output, `issue-3931-empty-${size.name}-${theme}.png`), animations: "disabled" });
      assert.deepEqual(pageErrors, [], `${size.name}px ${theme}: empty availability has no browser errors`);
      await emptyPage.close();

      const missingPage = await browser.newPage({ viewport: { width: size.width, height: size.height } });
      missingPage.on("pageerror", (error) => pageErrors.push(error.message));
      await missingPage.addInitScript((responses) => {
        globalThis.__issue3931Availability = { calls: 0, completed: 0, installs: 0, installRechecks: 0, responses };
      }, missingResponses);
      await missingPage.goto(`${vite.baseUrl}/tests/acceptance/issue-3885-harness-install.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
      await missingPage.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await missingPage.waitForFunction(() => globalThis.__issue3931Availability.completed >= 2);
      const missingDialog = missingPage.getByRole("dialog");
      assert.equal(await missingDialog.isVisible(), true, `${size.name}px ${theme}: confirmed-missing availability keeps Add Provider open`);
      assert.equal(await missingDialog.getByRole("button", { name: "Install Claude Code", exact: true }).count(), 1, `${size.name}px ${theme}: confirmed missing adapter offers Install`);
      assert.equal(await missingDialog.getByRole("button", { name: "Install Codex", exact: true }).count(), 0, `${size.name}px ${theme}: available adapter has no Install`);
      assert.equal(await missingDialog.getByRole("button", { name: "Install OpenCode", exact: true }).count(), 0, `${size.name}px ${theme}: unknown adapter has no Install`);
      await missingPage.screenshot({ path: path.join(output, `issue-3931-confirmed-missing-${size.name}-${theme}.png`), animations: "disabled" });
      assert.equal(await missingPage.evaluate(() => globalThis.__issue3931Availability.installRechecks), 0, `${size.name}px ${theme}: availability does not recheck as available before install`);
      await missingDialog.getByRole("button", { name: "Install Claude Code", exact: true }).click();
      await missingPage.waitForFunction(() => globalThis.__issue3931Availability.installs === 1 && globalThis.__issue3931Availability.installRechecks >= 1);
      await missingPage.waitForFunction(() => document.querySelector('[aria-label="Install Claude Code"]') === null);
      assert.equal(await missingPage.getByRole("dialog").isVisible(), true, `${size.name}px ${theme}: successful install recheck leaves Add Provider open`);
      assert.equal(await missingPage.getByRole("button", { name: /^Install / }).count(), 0, `${size.name}px ${theme}: completed recheck removes Install`);
      await missingPage.screenshot({ path: path.join(output, `issue-3931-confirmed-missing-rechecked-${size.name}-${theme}.png`), animations: "disabled" });
      assert.deepEqual(pageErrors, [], `${size.name}px ${theme}: confirmed-missing availability has no browser errors`);
      await missingPage.close();
      console.log(`PASS ${size.name} (${size.width}px) ${theme}: empty stays open; confirmed missing installs and rechecks`);
    }
  }
  console.log("PASS issue #3931 availability proof: empty and confirmed-missing states at desktop, 820, and 390px in dark and light themes");
} finally {
  await browser.close();
  await vite.server.close();
}
