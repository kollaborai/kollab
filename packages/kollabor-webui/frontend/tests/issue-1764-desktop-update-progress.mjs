import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");

async function main() {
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
    const updateNotice = opened.page.getByRole("status").filter({
      has: opened.page.getByRole("button", { name: "Update Now", exact: true }),
    });
    await updateNotice.getByRole("button", { name: "Update Now", exact: true }).click();
    await updateNotice.getByRole("button", { name: "Update Now", exact: true }).waitFor({ state: "visible" });

    // The native updater reports stages asynchronously after the web request hands off.
    await opened.page.evaluate(() => {
      window.dispatchEvent(new CustomEvent("kollab-update-progress", { detail: { stage: "downloading" } }));
    });
    const progress = opened.page.getByRole("status").filter({ hasText: "Downloading update" });
    await progress.waitFor({ state: "visible", timeout: 3_000 });
    await opened.page.screenshot({ path: path.join(repoRoot, "issue-1764-update-progress.png"), fullPage: true });

    // A second click cannot start another update while the native install is active.
    assert.equal(await updateNotice.getByRole("button", { name: "Update Now", exact: true }).isDisabled(), true);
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
