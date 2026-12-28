// Run npm run build, then node tests/network-error-3747.browser.mjs <screenshot directory>.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("Pass a screenshot directory");
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const view = await openPage(browser, baseUrl, makeFixtures({ poolEntries: [] }));
  let attempts = 0;
  await view.page.route("**/sessions", async (route) => {
    if (route.request().method() === "POST") {
      attempts += 1;
      return route.abort("failed");
    }
    return route.fulfill({ json: { sessions: [], offline: [], hidden: [] } });
  });
  await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  const start = view.page.getByRole("button", { name: "Start Session", exact: true }).last();
  await start.click();
  await view.page.getByText("Kollab is not answering. Try again in a moment.", { exact: true }).first().waitFor();
  assert.equal(await start.isEnabled(), true);
  await fs.mkdir(output, { recursive: true });
  await view.page.screenshot({ path: path.join(output, "network-error-3747.png") });
  await start.click();
  await view.page.getByText("Kollab is not answering. Try again in a moment.", { exact: true }).first().waitFor();
  assert.equal(attempts, 2);
  assert.equal(await start.isEnabled(), true);
  assert.deepEqual(view.pageErrors, []);
  await view.context.close();
  console.log("PASS: unanswered session requests show a retryable message twice; saved network-error-3747.png");
} finally {
  await browser?.close();
  await server.close();
}
