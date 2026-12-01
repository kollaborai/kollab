// #1442: show the effective model mismatch without guessing its cause.
// Usage: node tests/issue-1442-model-choice-browser-acceptance.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

import {
  launchAcceptanceBrowser,
  makeFixtures,
  openPage,
  openVite,
} from "./learn-browser-acceptance.mjs";

const screenshotName = "issue-1442-profile-switch-diagnosis.png";

async function main() {
  const outputDir = process.argv[2];
  if (!outputDir) {
    throw new Error(
      "Usage: node tests/issue-1442-model-choice-browser-acceptance.mjs <output folder>",
    );
  }
  await fs.mkdir(outputDir, { recursive: true });

  const { server, baseUrl } = await openVite();
  let browser;
  let view;
  try {
    browser = await launchAcceptanceBrowser();
    const session = {
      session_id: "issue-1442-existing-coordinator",
      name: "Existing Coordinator",
      agent: "default",
      identity: "issue-1442-coordinator",
      profile: "review",
      model: "prior-model",
      effort: "medium",
      workspace: "/learn-demo",
      active: true,
    };
    const fixtures = makeFixtures({
      sessions: [session],
      // The mocked daemon returns a different effective model, without claiming why.
      environmentModels: { default: "effective-model" },
    });
    const profileSwitches = [];
    const respond = fixtures.respond;
    const fixture = {
      ...fixtures,
      async respond(route) {
        const request = route.request();
        const url = new URL(request.url());
        const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
        if (request.method() === "GET" && endpoint === "/profiles") {
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              active: "review",
              default_loadout: null,
              profiles: [
                { name: "review", provider: "anthropic", model: "prior-model", effort: "medium" },
                { name: "openai-oauth", provider: "openai_responses", model: "requested-model", effort: "high" },
              ],
            }),
          });
        }
        if (request.method() === "GET" && endpoint === "/profiles/choices") {
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              choices: [
                { profile: "review", provider: "anthropic", model: "prior-model", effort: "medium" },
                { profile: "openai-oauth", provider: "openai_responses", model: "requested-model", effort: "high" },
              ],
              discovery: {},
            }),
          });
        }
        if (
          request.method() === "POST" &&
          url.pathname.endsWith("/sessions/issue-1442-existing-coordinator/profile")
        ) {
          const body = request.postDataJSON();
          profileSwitches.push(body);
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              ...session,
              profile: body.name,
              model: "effective-model",
              effort: body.effort,
            }),
          });
        }
        return respond(route);
      },
    };
    view = await openPage(browser, baseUrl, fixture);
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    const controls = view.page.getByRole("complementary", {
      name: "Session Controls",
      exact: true,
    });
    await controls.getByRole("button", { name: "Model", exact: true }).click();
    const profileResponse = view.page.waitForResponse(
      (response) => response.request().method() === "POST" &&
        new URL(response.url()).pathname.endsWith("/sessions/issue-1442-existing-coordinator/profile"),
    );
    await view.page
      .getByRole("group", { name: "openai-oauth", exact: true })
      .getByRole("option", { name: /requested-model/ })
      .click();
    assert.equal((await profileResponse).status(), 200);
    assert.deepEqual(profileSwitches, [
      { name: "openai-oauth", model: "requested-model", effort: "high" },
    ]);

    const diagnosis = controls.getByText(
      "openai-oauth kept effective-model · high. The provider reported a different effective model or effort.",
      { exact: true },
    );
    await diagnosis.waitFor({ state: "visible", timeout: 10_000 });
    await view.page.screenshot({
      path: path.join(outputDir, screenshotName),
      animations: "disabled",
    });
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    console.log(`Issue 1442 browser proof passed; screenshot: ${screenshotName}`);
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
