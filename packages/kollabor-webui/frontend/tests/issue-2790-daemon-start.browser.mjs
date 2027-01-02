// Run: node tests/issue-2790-daemon-start.browser.mjs <screenshot-folder>
// A mocked session state supplies the daemon uptime; no engine is needed.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("Provide a screenshot folder");
await mkdir(output, { recursive: true });
const session = { session_id: "diagnostics", name: "Diagnostics", agent: "coder", identity: "local-coder", profile: "default", workspace: "/demo", external: false };
const live = { name: "local-coder", agent_id: "diagnostics", state: "idle", current_task: "", solo: false, project: "/demo" };
const fixtures = makeFixtures({ sessions: [session], liveAgents: [live], history: [] });
const respond = fixtures.respond;
fixtures.respond = async (route) => {
  if (new URL(route.request().url()).pathname .endsWith("/sessions/diagnostics/state")) {
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ system: { daemon_pid: 1234, daemon_uptime_seconds: 8040, git_branch: "main" }, hub: { my_identity: "local-coder" }, processing: { is_processing: false } }) });
  }
  return respond(route);
};
const { server, baseUrl } = await openVite({
  configLoader: "runner",
  optimizeDeps: { entries: ["index.html"] },
});
const browser = await launchAcceptanceBrowser();
try {
  for (const width of [1280, 390]) {
    const view = await openPage(browser, baseUrl, fixtures, { viewport: { width, height: 900 }, isMobile: width === 390 });
    const { page } = view;
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    page.setDefaultTimeout(30_000);
    if (width === 390) await page.locator('[data-sidebar="trigger"]').first().click();
    await page.locator('[data-sidebar="footer-actions"] button[aria-label="Settings"]:visible').first().click();
    await page.getByRole("group", { name: "Settings scope" }).getByRole("button", { name: "Agent Settings", exact: true }).click();
    await page.getByRole("navigation", { name: "Settings areas" }).getByRole("button", { name: "Session", exact: true }).click();
    const line = page.getByText(/Background process: Running since/);
    await line.waitFor({ state: "visible" });
    assert.match(await line.textContent(), /\(2 h 14 min\)$/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `no sideways scroll at ${width}`);
    await line.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, `issue-2790-daemon-start-${width}.png`), animations: "disabled" });
    await view.context.close();
    console.log(`PASS the card names the start of the background process at ${width} px`);
  }
} finally {
  await browser.close();
  await server.close();
}
