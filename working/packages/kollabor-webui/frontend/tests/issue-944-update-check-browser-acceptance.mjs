import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-944-update-check");
const lastSuccess = Date.now() / 1000 - 3600;
const release = { version: "99.0.0", tag_name: "v99.0.0", name: "Kollab 99", url: "https://example.invalid/release", is_prerelease: false };
const CLOSE_FAILED = "Couldn’t save that this update is closed. Try again.";
const PUT_OFF_FAILED = "Couldn’t save that. Try Remind me later again.";

function response(status, extra = {}) {
  return {
    current_version: "0.15.3",
    status,
    available: status === "available",
    release: status === "available" ? release : null,
    checked_at: Date.now() / 1000,
    last_successful_check: lastSuccess,
    retry_after_seconds: null,
    retry_at: null,
    retry_reason: null,
    dismissed_version: null,
    snoozed_version: null,
    snoozed_until: null,
    notes: [],
    ...extra,
  };
}

// The engine's update routes, the same ones a phone reaches through the relay (#3048). Answers every check
// with current() and counts how many requests were made.
async function serveUpdateCheck(page, current) {
  const checks = { count: 0 };
  await page.route("**/update/check*", (route) => {
    checks.count += 1;
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(current()) });
  });
  return checks;
}

// Records the bodies posted to one update route, and answers them with the given status and body.
async function serveUpdateWrite(page, route, status, body) {
  const posted = [];
  await page.route(`**/update/${route}`, (request) => {
    posted.push(request.request().postDataJSON());
    return request.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  });
  return posted;
}

function waitForCheck(page) {
  return page.waitForResponse(
    (result) => result.request().method() === "GET" && new URL(result.url()).pathname === "/update/check",
    { timeout: 60_000 },
  );
}

// The notice must fit the phone (390px) and tablet (820px) widths. Restores the desktop width after.
async function checkFitsWidths(page, notice, name) {
  for (const width of [390, 820]) {
    await page.setViewportSize({ width, height: 844 });
    const bounds = await notice.boundingBox();
    assert.ok(bounds, `${name} notice is visible at ${width}px`);
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= width, `${name} notice fits ${width}px viewport`);
    await notice.screenshot({ path: path.join(screenshotDir, `issue-3048-${name}-${width}.png`) });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

async function main() {
  await fs.mkdir(screenshotDir, { recursive: true });
  // Pre-discover the app entry so Vite does not hold React's JSX runtime on a cold isolated cache.
  const { server, baseUrl } = await openVite({
    optimizeDeps: { entries: ["index.html"], holdUntilCrawlEnd: false },
  });
  let browser;
  try {
    browser = await launchAcceptanceBrowser();

    // A failed check on page load stays quiet: no notice, and no "up to date" claim.
    {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      const checks = await serveUpdateCheck(page, () => response("failed"));
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      await page.waitForLoadState("networkidle");
      assert.equal(await page.getByText("Couldn't check for updates.", { exact: false }).count(), 0);
      assert.equal(await page.getByText("Kollab is up to date.", { exact: false }).count(), 0);
      await context.close();
    }

    // An available release shows on load. Check Again shows a failure, Try Again shows the current result,
    // and closing the release keeps it closed after a reload.
    {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      let next = response("available");
      const checks = await serveUpdateCheck(page, () => next);
      const dismissed = await serveUpdateWrite(page, "dismiss", 200, { dismissed_version: "99.0.0" });
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      const available = page.getByRole("status").filter({ hasText: "A Kollab update is available." });
      await available.waitFor({ state: "visible", timeout: 30_000 });
      assert.equal(await available.getAttribute("title"), "Kollab 99.0.0 is available.");
      assert.doesNotMatch(await available.innerText(), /99\.0\.0/);
      await available.screenshot({ path: path.join(screenshotDir, "issue-3048-available.png") });
      await checkFitsWidths(page, available, "available");

      next = response("failed");
      await available.getByRole("button", { name: "Check Again", exact: true }).click();
      const refreshedFailure = page.getByRole("status").filter({ hasText: "Update check failed again." });
      await refreshedFailure.waitFor({ state: "visible", timeout: 30_000 });
      await refreshedFailure.screenshot({ path: path.join(screenshotDir, "issue-3048-refresh-failed.png") });
      await checkFitsWidths(page, refreshedFailure, "refresh-failed");

      next = response("current");
      await refreshedFailure.getByRole("button", { name: "Try Again", exact: true }).click();
      const current = page.getByRole("status").filter({ hasText: "Kollab is up to date." });
      await current.waitFor({ state: "visible", timeout: 30_000 });
      await current.screenshot({ path: path.join(screenshotDir, "issue-3048-current-after-check.png") });
      await checkFitsWidths(page, current, "current-after-check");

      next = response("available");
      const availableCheck = waitForCheck(page);
      await Promise.all([
        page.reload({ waitUntil: "domcontentloaded", timeout: 60_000 }),
        availableCheck,
      ]);
      await available.waitFor({ state: "visible", timeout: 30_000 });
      await available.getByRole("button", { name: "Dismiss", exact: true }).click();
      await available.waitFor({ state: "hidden", timeout: 30_000 });
      assert.deepEqual(dismissed, [{ version: "99.0.0" }]);

      next = response("available", { dismissed_version: "99.0.0" });
      const checksBeforeClosedReload = checks.count;
      const closedCheck = waitForCheck(page);
      await Promise.all([
        page.reload({ waitUntil: "domcontentloaded", timeout: 60_000 }),
        closedCheck,
      ]);
      await page.waitForLoadState("networkidle");
      assert.ok(checks.count > checksBeforeClosedReload, "the reload asked the server for its update state");
      assert.equal(await available.count(), 0, "a closed release stays closed after a reload");
      await context.close();
    }

    // Remind me later hides the release now, and it stays hidden on the next load until the engine's time passes.
    {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      let next = response("available");
      const checks = await serveUpdateCheck(page, () => next);
      const remindedLater = await serveUpdateWrite(page, "remind-later", 200, { snoozed_version: "99.0.0" });
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      const available = page.getByRole("status").filter({ hasText: "A Kollab update is available." });
      await available.waitFor({ state: "visible", timeout: 30_000 });
      await available.getByRole("button", { name: "Remind me later", exact: true }).click();
      await available.waitFor({ state: "hidden", timeout: 30_000 });
      assert.deepEqual(remindedLater, [{ version: "99.0.0" }]);

      next = response("available", {
        snoozed_version: "99.0.0",
        snoozed_until: Date.now() / 1000 + 24 * 60 * 60,
      });
      const checksBeforeReload = checks.count;
      const snoozedCheck = waitForCheck(page);
      await Promise.all([
        page.reload({ waitUntil: "domcontentloaded", timeout: 60_000 }),
        snoozedCheck,
      ]);
      await page.waitForLoadState("networkidle");
      assert.ok(checks.count > checksBeforeReload, "the reload asked the server for its update state");
      assert.equal(await available.count(), 0, "a release put off for a day stays hidden on the next load");
      await context.close();
    }

    // A close or a remind the computer cannot record keeps the notice open and says so, with the button still there.
    {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      await serveUpdateCheck(page, () => response("available"));
      await serveUpdateWrite(page, "dismiss", 500, { detail: "The engine could not write the notice." });
      await serveUpdateWrite(page, "remind-later", 500, { detail: "The engine could not write the notice." });
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      const available = page.getByRole("status").filter({ hasText: "A Kollab update is available." });
      await available.waitFor({ state: "visible", timeout: 30_000 });

      await available.getByRole("button", { name: "Remind me later", exact: true }).click();
      const putOffFailed = page.getByRole("status").filter({ hasText: PUT_OFF_FAILED });
      await putOffFailed.waitFor({ state: "visible", timeout: 30_000 });
      await putOffFailed.getByRole("button", { name: "Dismiss", exact: true }).click();
      const closeFailed = page.getByRole("status").filter({ hasText: CLOSE_FAILED });
      await closeFailed.waitFor({ state: "visible", timeout: 30_000 });
      assert.equal(await closeFailed.getByRole("button", { name: "Remind me later", exact: true }).count(), 1);
      await closeFailed.screenshot({ path: path.join(screenshotDir, "issue-3048-close-failed.png") });
      await context.close();
    }

    // A failed desktop install closes for this page only. Nothing is recorded, so the release is back on the next load.
    {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      await serveUpdateCheck(page, () => response("available"));
      const dismissed = await serveUpdateWrite(page, "dismiss", 200, { dismissed_version: "99.0.0" });
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      const available = page.getByRole("status").filter({ hasText: "A Kollab update is available." });
      await available.waitFor({ state: "visible", timeout: 30_000 });
      await page.evaluate(() => window.dispatchEvent(new CustomEvent("kollab-update-progress", {
        detail: { stage: "failed", error: "Test install failure" },
      })));
      const installFailure = page.getByRole("alert").filter({ hasText: "Couldn’t update Kollab." });
      await installFailure.waitFor({ state: "visible", timeout: 30_000 });
      await installFailure.getByRole("button", { name: "Dismiss", exact: true }).click();
      await installFailure.waitFor({ state: "hidden", timeout: 30_000 });
      assert.deepEqual(dismissed, [], "a failed desktop install is not recorded as closed");
      const restoredCheck = waitForCheck(page);
      await Promise.all([
        page.reload({ waitUntil: "domcontentloaded", timeout: 60_000 }),
        restoredCheck,
      ]);
      await available.waitFor({ state: "visible", timeout: 30_000 });
      await context.close();
    }

    // Each manual Check Again answer shows, from a page that started with an available release.
    for (const [name, body, text] of [
      ["current", response("current"), "Kollab is up to date."],
      ["disabled", response("disabled"), "Update checks are off."],
      ["rate-limited", response("failed", {
        retry_after_seconds: 3600,
        retry_at: Date.now() / 1000 + 3600,
        retry_reason: "rate_limit",
      }), "GitHub is rate limiting checks"],
    ]) {
      const { page, context } = await openPage(browser, baseUrl, makeFixtures());
      let next = response("available");
      await serveUpdateCheck(page, () => next);
      const initialCheck = waitForCheck(page);
      await Promise.all([
        page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 60_000 }),
        initialCheck,
      ]);
      const available = page.getByRole("status").filter({ hasText: "A Kollab update is available." });
      await available.waitFor({ state: "visible", timeout: 30_000 });
      next = body;
      await available.getByRole("button", { name: "Check Again", exact: true }).click();
      const notice = page.getByRole("status").filter({ hasText: text });
      await notice.waitFor({ state: "visible", timeout: 30_000 });
      if (name === "rate-limited") {
        assert.equal(await notice.getByRole("button", { name: "Try Again", exact: true }).isDisabled(), true);
      }
      await notice.screenshot({ path: path.join(screenshotDir, `issue-3048-manual-${name}.png`) });
      for (const width of [390, 820]) {
        await page.setViewportSize({ width, height: 844 });
        const bounds = await notice.boundingBox();
        assert.ok(bounds, `${name} notice is visible at ${width}px`);
        assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= width, `${name} notice fits ${width}px viewport`);
        await notice.screenshot({ path: path.join(screenshotDir, `issue-3048-manual-${name}-${width}.png`) });
      }
      await context.close();
    }

    console.log(
      "Browser proof passed. Desktop 1280px: passive failed load shows nothing; available release shows; Check Again " +
      "shows failure, Try Again shows current; closing keeps it closed after reload; Remind me later hides it until " +
      "the engine's time passes; a refused close or remind keeps the notice open with its message; a failed desktop " +
      "install is not recorded as closed. Widths 390px and 820px: available, refresh-failed, current-after-check " +
      "(fit check + screenshot); current, disabled and rate-limited manual results (fit check + screenshot; " +
      "rate-limited also asserts Try Again is disabled). Every check used the engine's /update/check path. " +
      `Screenshots: ${screenshotDir}`,
    );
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
