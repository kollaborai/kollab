// Run after `npm run build`:
//   node tests/branch-selector-force-delete-3100.browser-proof.mjs <output-folder>
// Add --no-screenshot to run the browser assertions without writing image artifacts.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const noScreenshot = process.argv.includes("--no-screenshot");
const outputArg = process.argv.slice(2).find((arg) => !arg.startsWith("--"));
const outputFolder = noScreenshot
  ? null
  : path.resolve(
      outputArg ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "kollab-branch-selector-force-delete-3100"),
    );
const unmergedTip = "1a2b3c4d".repeat(5);
const movedTip = "5e6f7081".repeat(5);
const longBranchName = `feature/${"long-branch-label-".repeat(5)}end`;
const movedMessage = `Branch "topic" moved from ${unmergedTip} to ${movedTip} after confirmation. Nothing was deleted.`;
const branchList = [
  { name: "main", isCurrent: true, isRemote: false, lastCommit: "2e4a6c8d" },
  { name: "topic", isCurrent: false, isRemote: false, lastCommit: unmergedTip },
  { name: longBranchName, isCurrent: false, isRemote: false, lastCommit: "9a8b7c6d" },
];
const overflowRecords = [];

async function recordLayout(page, viewportWidth, stage) {
  const layout = await page.evaluate(() => ({
    viewportWidth: document.documentElement.clientWidth,
    documentWidth: document.documentElement.scrollWidth,
    openPanels: [...document.querySelectorAll('[role="menu"], [role="alertdialog"]')].map((element) => {
      const bounds = element.getBoundingClientRect();
      return {
        role: element.getAttribute("role"),
        width: element.clientWidth,
        scrollWidth: element.scrollWidth,
        overflowingChildren: [...element.querySelectorAll("*")]
          .map((child) => ({ child, rect: child.getBoundingClientRect() }))
          .filter(({ rect }) => rect.left < bounds.left - 1 || rect.right > bounds.right + 1)
          .map(({ child, rect }) => ({
            tag: child.tagName,
            className: typeof child.className === "string" ? child.className : "",
            left: rect.left - bounds.left,
            right: rect.right - bounds.left,
            width: child.clientWidth,
            scrollWidth: child.scrollWidth,
            overflowWrap: getComputedStyle(child).overflowWrap,
            wordBreak: getComputedStyle(child).wordBreak,
            text: child.textContent?.trim().slice(0, 120),
          })),
      };
    }),
  }));
  assert.ok(
    layout.documentWidth <= layout.viewportWidth + 1,
    `${stage} overflows horizontally at ${viewportWidth}px: ${JSON.stringify(layout)}`,
  );
  for (const panel of layout.openPanels) {
    assert.ok(
      panel.scrollWidth <= panel.width + 1,
      `${stage} ${panel.role} overflows horizontally at ${viewportWidth}px: ${JSON.stringify(panel)}`,
    );
  }
  overflowRecords.push({ viewportWidth, stage, ...layout });
}

async function saveShot(page, name) {
  if (!outputFolder) return;
  await page.screenshot({ path: path.join(outputFolder, name), fullPage: true, animations: "disabled" });
}

async function makePage(browser, baseUrl, scenario, width, height) {
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: 1,
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  const pageErrors = [];
  const consoleErrors = [];
  const requests = [];
  page.setDefaultTimeout(10_000);
  page.setDefaultNavigationTimeout(60_000);
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
  });

  await page.route("**/api/config", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ engine_url: baseUrl, token: "branch-selector-proof-token" }),
  }));
  await page.route("**/sessions/branch-selector-force-delete-3100/code/git**", async (route) => {
    const payload = route.request().postDataJSON();
    requests.push(payload);
    if (payload.action === "list_branches") {
      const branches = payload.workspace === "/proof/empty" ? [] : branchList;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { branches, current: "main" } }),
      });
    }
    if (payload.action === "delete_branch" && payload.branchName === "topic" && !payload.force) {
      return route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: { code: "not_fully_merged", message: "Branch has unmerged commits", tip: unmergedTip },
        }),
      });
    }
    if (
      payload.action === "delete_branch" &&
      payload.branchName === "topic" &&
      payload.force &&
      payload.expectedTip === unmergedTip
    ) {
      return route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: { code: "branch_moved", message: movedMessage, tip: movedTip },
        }),
      });
    }
    return route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ success: false, error: { code: "unexpected_request", message: "Unexpected staged Git request" } }),
    });
  });

  await page.goto(`${baseUrl}/tests/branch-selector-force-delete-3100.fixture.html?scenario=${scenario}`, {
    waitUntil: "domcontentloaded",
  });
  try {
    await page.getByRole("button", { name: "Switch git branch" }).waitFor({ state: "visible" });
  } catch (error) {
    throw new Error(
      `branch selector did not mount for ${scenario}: ${error}; page errors ${JSON.stringify(pageErrors)}; console errors ${JSON.stringify(consoleErrors)}; requests ${JSON.stringify(requests)}`,
    );
  }
  await page.waitForFunction(() => document.querySelector('[data-testid="branch-selector-trigger"]')?.textContent?.includes("main"));
  return { context, page, pageErrors, consoleErrors, requests };
}

async function run() {
  if (outputFolder) await mkdir(outputFolder, { recursive: true });
  const { server, baseUrl } = await openVite({
    optimizeDeps: { entries: ["tests/branch-selector-force-delete-3100.fixture.tsx"] },
  });
  let browser;
  try {
    browser = await launchAcceptanceBrowser();
    for (const [width, height] of [[390, 844], [820, 900]]) {
      const empty = await makePage(browser, baseUrl, "empty", width, height);
      try {
        await empty.page.getByRole("button", { name: "Switch git branch" }).click();
        await empty.page.getByText("No branches found", { exact: true }).waitFor();
        await recordLayout(empty.page, width, "empty branch list");
        await saveShot(empty.page, `branch-selector-empty-${width}.png`);
      } finally {
        await empty.context.close();
      }

      const filled = await makePage(browser, baseUrl, "filled", width, height);
      try {
        await filled.page.getByRole("button", { name: "Switch git branch" }).click();
        await filled.page.getByRole("menuitem", { name: "Branch topic", exact: true }).waitFor();
        await filled.page.locator(`[data-branch="${longBranchName}"]`).waitFor();
        await recordLayout(filled.page, width, "filled branch list with long name");
        await saveShot(filled.page, `branch-selector-filled-long-${width}.png`);

        await filled.page.getByRole("button", { name: "Delete branch topic", exact: true }).click();
        const initialConfirm = filled.page.getByRole("alertdialog");
        await initialConfirm.getByRole("button", { name: "Delete", exact: true }).waitFor();
        await initialConfirm.getByRole("button", { name: "Delete", exact: true }).click();

        const forceConfirm = filled.page.getByRole("alertdialog");
        await forceConfirm.getByText(`Commit: ${unmergedTip}`, { exact: true }).waitFor();
        await forceConfirm.getByText(`Restore: git branch 'topic' ${unmergedTip}`, { exact: true }).waitFor();
        await forceConfirm.getByText('This will force delete "topic" even if it has unmerged changes.', { exact: true }).waitFor();
        await recordLayout(filled.page, width, "force-delete confirmation");
        await saveShot(filled.page, `branch-selector-force-confirm-${width}.png`);

        await forceConfirm.getByRole("button", { name: "Force Delete", exact: true }).click();
        await forceConfirm.getByText(movedMessage, { exact: true }).waitFor();
        await recordLayout(filled.page, width, "moved-branch response");
        await saveShot(filled.page, `branch-selector-moved-error-${width}.png`);

        const deleteRequests = filled.requests.filter((request) => request.action === "delete_branch");
        assert.equal(deleteRequests.length, 2, "the proof must stage the refusal and the force-delete request");
        assert.equal(deleteRequests[0].force, false);
        assert.equal(deleteRequests[1].force, true);
        assert.equal(deleteRequests[1].expectedTip, unmergedTip, "force delete must send the tip shown in the confirmation");

        await forceConfirm.getByRole("button", { name: "Cancel", exact: true }).click();
        await filled.page.getByRole("button", { name: "Switch git branch" }).click();
        await filled.page.getByRole("menuitem", { name: "Branch topic", exact: true }).waitFor();
        await recordLayout(filled.page, width, "branch retained after moved response");
        assert.deepEqual(filled.pageErrors, [], "the branch selector proof must not raise browser errors");
        assert.equal(filled.consoleErrors.length, 2, "only the two staged conflict responses should be logged by fetch");
        assert.ok(
          filled.consoleErrors.every((message) => message.includes("status of 409")),
          `unexpected browser console errors: ${JSON.stringify(filled.consoleErrors)}`,
        );
      } finally {
        await filled.context.close();
      }
    }
    if (outputFolder) {
      await writeFile(path.join(outputFolder, "overflow.json"), `${JSON.stringify(overflowRecords, null, 2)}\n`);
    }
    process.stdout.write("Branch selector force-delete browser proof passed at 390px and 820px.\n");
  } finally {
    await browser?.close();
    await server.close();
  }
}

await run();
