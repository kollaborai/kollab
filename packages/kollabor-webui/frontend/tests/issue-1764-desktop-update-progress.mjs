import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-1764-proof"));

async function main() {
  fs.mkdirSync(screenshotDir, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  try {
    browser = await launchAcceptanceBrowser();
    const fixtures = makeFixtures({ update: { version: "999.2.0", url: "https://example.invalid/notes" } });
    const respond = fixtures.respond;
    fixtures.respond = async (route) => {
      const request = route.request();
      if (new URL(request.url()).pathname === "/api/update/apply") {
        fixtures.requests.push({ method: "POST", endpoint: "/update/apply", body: null });
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ success: true, changed: false, message: "", method: "app" }),
        });
      }
      return respond(route);
    };

    const opened = await openPage(browser, baseUrl, fixtures);
    await opened.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await opened.page.getByRole("button", { name: "Learn", exact: true }).waitFor({ state: "visible", timeout: 60_000 });
    const updateNotice = opened.page.getByRole("status").filter({
      has: opened.page.getByRole("button", { name: "Update Now", exact: true }),
    });
    await updateNotice.getByRole("button", { name: "Update Now", exact: true }).waitFor({ state: "visible", timeout: 5_000 });
    await updateNotice.getByRole("button", { name: "Update Now", exact: true }).click();
    await updateNotice.getByRole("button", { name: "Update Now", exact: true }).waitFor({ state: "visible" });

    // The native updater reports stages asynchronously after the web request hands off.
    await opened.page.evaluate(() => {
      window.dispatchEvent(new CustomEvent("kollab-update-progress", { detail: { stage: "downloading" } }));
    });
    const progress = opened.page.getByRole("status").filter({ hasText: "Downloading update" });
    await progress.waitFor({ state: "visible", timeout: 3_000 });
    await progress.getByText(/agents it started will stop/).waitFor({ state: "visible" });
    await opened.page.screenshot({ path: path.join(screenshotDir, "issue-1764-update-progress.png"), fullPage: true });

    // A second click cannot start another update while the native install is active.
    assert.equal(await opened.page.getByRole("button", { name: "Update Now", exact: true }).count(), 0);
    assert.equal(fixtures.requests.filter((request) => request.endpoint === "/update/apply").length, 1);

    for (const [stage, text] of [
      ["verifying", "Verifying update"],
      ["installing", "Installing update"],
      ["restarting", "Restarting Kollab"],
    ]) {
      await opened.page.evaluate((nextStage) => {
        window.dispatchEvent(new CustomEvent("kollab-update-progress", { detail: { stage: nextStage } }));
      }, stage);
      await opened.page.getByRole("status").filter({ hasText: text }).waitFor({ state: "visible" });
    }

    await opened.page.evaluate(() => {
      window.dispatchEvent(new CustomEvent("kollab-update-progress", {
        detail: { stage: "failed", error: "The app could not be verified." },
      }));
    });
    await opened.page.getByText(/couldn’t update Kollab\. The app could not be verified\./i).waitFor({ state: "visible" });
    await opened.page.getByRole("button", { name: "Try update again", exact: true }).waitFor({ state: "visible" });
    console.log("Desktop update progress browser proof passed; screenshot: issue-1764-update-progress.png");
    await opened.context.close();
  } finally {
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
