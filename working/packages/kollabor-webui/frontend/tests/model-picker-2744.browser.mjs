// #2744: show added Providers in the chat model picker without built-in entries or warnings.
// Usage: node tests/model-picker-2744.browser.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const screenshotName = "issue-2744-model-picker-added-providers.png";
const session = {
  session_id: "issue-2744-model-picker-session",
  name: "Model picker proof",
  agent: "coder",
  identity: "local-coder",
  profile: "Codex",
  model: "gpt-6-luna",
  workspace: "/learn-demo",
  external: false,
};

async function main() {
  const outputDir = process.argv[2];
  if (!outputDir) throw new Error("Usage: node tests/model-picker-2744.browser.mjs <output folder>");
  await fs.mkdir(outputDir, { recursive: true });

  const { server, baseUrl } = await openVite();
  let browser;
  try {
    browser = await launchAcceptanceBrowser();
    const fixtures = makeFixtures({ sessions: [session] });
    fixtures.profiles.profiles = [
      { name: "Codex", provider: "acp", model: "gpt-6-luna", acp_command: ["codex-acp"] },
      { name: "claude-code", provider: "acp", is_builtin: true, acp_command: ["claude-agent-acp"] },
      { name: "codex-cli", provider: "acp", is_builtin: true, acp_command: ["codex-acp"] },
    ];
    const respond = fixtures.respond;
    fixtures.respond = async (route) => {
      const url = new URL(route.request().url());
      const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
      if (route.request().method() === "GET" && endpoint === "/profiles/choices") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            choices: [
              { profile: "Codex", provider: "acp", model: "gpt-6-luna", effort: "" },
              { profile: "claude-code", provider: "acp", model: "sonnet", effort: "" },
              { profile: "codex-cli", provider: "acp", model: "gpt-6-luna", effort: "" },
            ],
            discovery: { "claude-code": { status: "unavailable", message: "not installed" } },
          }),
        });
      }
      return respond(route);
    };

    const view = await openPage(browser, baseUrl, fixtures, { viewport: { width: 1280, height: 900 } });
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 120_000 });
    await view.page.locator(`[data-sidebar="sidebar"] button[title*="${session.name}"]`).click();
    await view.page.getByRole("button", { name: "Model", exact: true }).click();
    const rail = view.page.getByRole("navigation", { name: "Model sources" });
    await rail.waitFor({ state: "visible" });
    assert.equal(await rail.getByRole("button", { name: "Codex", exact: true }).count(), 1);
    assert.equal(await rail.getByRole("button", { name: "claude-code", exact: true }).count(), 0);
    assert.equal(await view.page.getByRole("status").filter({ hasText: "claude-code" }).count(), 0);
    await view.page.screenshot({ path: path.join(outputDir, screenshotName), animations: "disabled" });
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    await view.context.close();
    console.log(`Issue 2744 browser proof passed; screenshot: ${screenshotName}`);
  } finally {
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
