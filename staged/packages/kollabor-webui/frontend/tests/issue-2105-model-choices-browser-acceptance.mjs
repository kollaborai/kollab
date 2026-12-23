// #2105: the cold boot model list survives profile loading without a redundant request.
// Usage: node tests/issue-2105-model-choices-browser-acceptance.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const screenshotName = "issue-2105-model-choices-after-profile-load.png";

async function main() {
  const outputDir = process.argv[2];
  if (!outputDir) throw new Error("Usage: node tests/issue-2105-model-choices-browser-acceptance.mjs <output folder>");
  await fs.mkdir(outputDir, { recursive: true });

  const { server, baseUrl } = await openVite({
    configLoader: "runner",
    optimizeDeps: { entries: ["index.html"] },
  });
  let browser;
  let view;
  try {
    browser = await launchAcceptanceBrowser();
    const session = {
      session_id: "issue-2105-existing-session",
      name: "Existing session",
      agent: "default",
      identity: "issue-2105-agent",
      profile: "default",
      model: "gpt-6-luna",
      effort: "max",
      workspace: "/learn-demo",
      active: true,
    };
    const fixtures = makeFixtures({ sessions: [session] });
    const fixture = {
      ...fixtures,
      async respond(route) {
        const request = route.request();
        const endpoint = new URL(request.url()).pathname.replace(/^\/api(?=\/)/, "");
        if (request.method() === "GET" && endpoint === "/profiles") {
          await new Promise((resolve) => setTimeout(resolve, 700));
        }
        if (request.method() === "GET" && endpoint === "/profiles/choices") {
          fixtures.requests.push({ method: "GET", endpoint, body: null });
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              choices: [{ profile: "default", provider: "openai_responses", model: "boot-catalog-model", effort: "max" }],
              discovery: {},
            }),
          });
        }
        return fixtures.respond(route);
      },
    };
    view = await openPage(browser, baseUrl, fixture);
    await view.page.goto(baseUrl, { waitUntil: "commit", timeout: 90_000 });
    try {
      await view.page.waitForFunction(
        () => document.querySelector('[aria-label="Session Controls"]') !== null,
        null,
        { timeout: 90_000 },
      );
    } catch (error) {
      const bodyText = await view.page.locator("body").innerText().catch(() => "");
      throw new Error(
        `${error.message}; page errors: ${view.pageErrors.join(" | ") || "none"}; ` +
          `console errors: ${view.consoleErrors.join(" | ") || "none"}; ` +
          `body: ${bodyText.slice(0, 300) || "empty"}`,
      );
    }
    await new Promise((resolve) => setTimeout(resolve, 1800));

    const coldBootChoiceRequests = fixture.requests.filter((request) => request.endpoint === "/profiles/choices");
    assert.equal(coldBootChoiceRequests.length, 1, "profile loading should not trigger a second cold boot request");

    const controls = view.page.getByRole("complementary", { name: "Session Controls", exact: true });
    await controls.getByRole("button", { name: "Model", exact: true }).click();
    await view.page.getByRole("option", { name: "boot-catalog-model", exact: true }).waitFor({ state: "visible", timeout: 5000 });
    await view.page.screenshot({ path: path.join(outputDir, screenshotName), animations: "disabled" });
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    console.log(`Issue 2105 browser proof passed; screenshot: ${screenshotName}`);
  } finally {
    await view?.context.close();
    await browser?.close();
    await server.close();
  }
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  main().catch((error) => {
    console.error(error.stack ?? error);
    process.exitCode = 1;
  });
}
