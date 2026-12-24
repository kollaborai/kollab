// Browser proof for #2312: sidebar Start restores an offline agent's saved model, effort and chat.
// Run from the frontend directory: node tests/agent-model-restore-2312-browser-acceptance.mjs <artifact-dir>
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "agent-model-restore-2312-proof"));
const remembered = { profile: "review", provider: "anthropic", model: "claude-haiku", effort: "low" };
fs.mkdirSync(outputDir, { recursive: true });

const { server, baseUrl } = await openVite();
let browser;
let view;
try {
  browser = await launchAcceptanceBrowser();
  const fixtures = makeFixtures({
    offline: [{ identity: "local-coder", workspace: "/learn-demo", last_ran: Date.now() / 1000 }],
    restoredPick: remembered,
    history: [{ role: "assistant", content: "Restored conversation from before restart." }],
  });
  view = await openPage(browser, baseUrl, fixtures);
  view.page.setDefaultNavigationTimeout(180_000);
  await view.page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 180_000 });

  const offlineRow = view.page.getByTestId("offline-local-coder");
  try {
    await offlineRow.waitFor({ state: "visible", timeout: 120_000 });
  } catch (error) {
    console.error("Offline row did not render:", JSON.stringify({
      body: (await view.page.locator("body").innerText()).slice(0, 2000),
      rowCount: await offlineRow.count(),
      requests: fixtures.requests,
      pageErrors: view.pageErrors,
      consoleErrors: view.consoleErrors,
    }));
    throw error;
  }
  const createResponse = view.page.waitForResponse(
    (response) => response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/sessions"),
  );
  await offlineRow.click();

  const payload = await fixtures.createRequest;
  assert.equal(payload.identity, "local-coder");
  assert.equal(payload.workspace, "/learn-demo");
  assert.equal(payload.restore_pick, true, "sidebar Start must ask the engine to restore this agent's saved choice");
  assert.equal((await createResponse).status(), 200);

  const controls = view.page.getByRole("complementary", { name: "Session Controls", exact: true });
  await controls.waitFor({ state: "visible" });
  const model = controls.getByRole("button", { name: "Model", exact: true });
  await model.waitFor({ state: "visible" });
  assert.equal(await model.getAttribute("aria-description"), "claude-haiku · low · review");
  await view.page.getByText("Restored conversation from before restart.", { exact: true }).waitFor({ state: "visible" });
  assert.deepEqual(fixtures.profileSwitches(), [], "a restored choice must not be replaced with the folder default");
  assert.deepEqual(view.pageErrors, [], "the restored chat must render without browser errors");
  assert.deepEqual(view.consoleErrors, [], "the restored chat must render without console errors");

  const screenshotPath = path.join(outputDir, "restored-offline-agent.png");
  await view.page.screenshot({ path: screenshotPath, fullPage: true });
  console.log(`Agent model restore browser acceptance passed; screenshot ${screenshotPath}`);
} finally {
  await view?.context.close();
  await browser?.close();
  await server.close();
}
