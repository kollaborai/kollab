// Run with `node tests/git-panel-3089.browser-proof.mjs [output folder]`.
// Uses the production GitPanel and EditorPane with synthetic repository responses.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const testsDir = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(testsDir, "..");
const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-git-panel-3089-proof"));
const stashScreenshot = path.join(outputDir, "git-panel-3089-stashes.png");
const diffScreenshot = path.join(outputDir, "git-panel-3089-commit-diff.png");
const commitHash = "c".repeat(40);
const patch = [
  "diff --git a/src/git-panel.ts b/src/git-panel.ts",
  "index 0123456..abcdef0 100644",
  "--- a/src/git-panel.ts",
  "+++ b/src/git-panel.ts",
  "@@ -1,4 +1,4 @@",
  " export function stateLabel() {",
  '-  return "loading";',
  '+  return "ready";',
  " }",
].join("\n");

const vite = await createServer({
  root,
  configFile: path.join(root, "vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
});
let browser;
try {
  await mkdir(outputDir, { recursive: true });
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite must expose its local listener address");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { executablePath: chromium.executablePath() }),
    ...(process.platform === "linux" ? { args: ["--no-sandbox"] } : {}),
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 820 }, deviceScaleFactor: 1 });
  const errors = [];
  const actions = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    if (document.documentElement) document.documentElement.classList.add("dark");
    else document.addEventListener("DOMContentLoaded", () => document.documentElement.classList.add("dark"), { once: true });
  });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname === "/api/config") return route.fulfill({ json: { engine_url: origin } });
    if (url.pathname !== "/sessions/fixture/code/git") return route.continue();

    const request = route.request().postDataJSON();
    actions.push(request.action);
    let data = {};
    if (request.action === "status") {
      data = { branch: "main", upstream: null, ahead: 0, behind: 0, files: [] };
    } else if (request.action === "list_branches") {
      data = { current: "main", branches: [{ name: "main", isCurrent: true, isRemote: false }] };
    } else if (request.action === "list_stashes") {
      data = {
        ok: true,
        stashes: [
          {
            id: "0",
            message: "Refine stash row content for narrow panels",
            branch: "feature/git-panel",
            date: "2 hours ago",
            commitHash: "a".repeat(40),
          },
          {
            id: "1",
            message: "Tune theme token mapping",
            branch: "main",
            date: "yesterday",
            commitHash: "b".repeat(40),
          },
        ],
      };
    } else if (request.action === "log") {
      data = {
        entries: [{ hash: commitHash, shortHash: "c0ffee1", message: "colorful commit fixture", author: "Kollab", date: "today", refs: "" }],
      };
    } else if (request.action === "show_commit") {
      assert.equal(request.commitHash, commitHash);
      data = { content: patch };
    }
    return route.fulfill({ json: { success: true, data } });
  });

  await page.goto(`${origin}/tests/acceptance/commit-view.html`, { waitUntil: "commit" });
  await page.getByRole("button", { name: "Stashes", exact: true }).waitFor({ state: "visible", timeout: 90_000 });
  const panel = page.locator("#root > div > div").first();
  const panelBox = await panel.boundingBox();
  assert.ok(panelBox, "the Git panel should be visible");
  assert.equal(Math.round(panelBox.width), 240, "the stash screenshot should use the default sidebar width");

  await page.getByRole("button", { name: "Stashes", exact: true }).click();
  const rows = page.getByRole("listitem");
  await rows.first().getByText("Refine stash row content for narrow panels", { exact: true }).waitFor({ state: "visible" });
  assert.equal(await rows.count(), 2, "both populated stash rows should be visible");
  const firstRow = rows.nth(0);
  await firstRow.getByText("feature/git-panel", { exact: true }).waitFor({ state: "visible" });
  await firstRow.getByText("2 hours ago", { exact: true }).waitFor({ state: "visible" });
  const applyButton = firstRow.getByRole("button", { name: "Apply Refine stash row content for narrow panels" });
  const deleteButton = firstRow.getByRole("button", { name: "Delete Refine stash row content for narrow panels" });
  assert.equal(await applyButton.isVisible(), true, "the Apply action should be visible at rest");
  assert.equal(await deleteButton.isVisible(), true, "the Delete action should be visible at rest");
  await page.screenshot({ path: stashScreenshot, fullPage: true, animations: "disabled" });

  await page.getByRole("button", { name: "Log", exact: true }).click();
  await page.getByText("colorful commit fixture", { exact: true }).waitFor({ state: "visible" });
  await page.getByTitle("Open commit diff").click();
  await page.waitForFunction(
    () => document.querySelector(".monaco-editor .kollab-diff-added") && document.querySelector(".monaco-editor .kollab-diff-removed"),
    { timeout: 30_000 },
  );
  const colors = await page.evaluate(() => {
    const added = document.querySelector(".monaco-editor .kollab-diff-added");
    const removed = document.querySelector(".monaco-editor .kollab-diff-removed");
    const probe = document.createElement("span");
    document.body.append(probe);
    probe.style.color = "var(--highlight)";
    const expectedAdded = getComputedStyle(probe).color;
    probe.style.color = "var(--destructive)";
    const expectedRemoved = getComputedStyle(probe).color;
    probe.style.color = "var(--foreground)";
    const foreground = getComputedStyle(probe).color;
    probe.remove();
    if (!added || !removed) throw new Error("The diff patch decorations were not rendered.");
    return {
      addedText: added.textContent,
      removedText: removed.textContent,
      added: getComputedStyle(added).color,
      removed: getComputedStyle(removed).color,
      expectedAdded,
      expectedRemoved,
      foreground,
    };
  });
  assert.match(colors.addedText ?? "", /ready/);
  assert.match(colors.removedText ?? "", /loading/);
  assert.equal(colors.added, colors.expectedAdded, "added patch lines should use the highlight token");
  assert.equal(colors.removed, colors.expectedRemoved, "removed patch lines should use the destructive token");
  assert.notEqual(colors.added, colors.removed, "added and removed patch lines should have distinct colors");
  assert.notEqual(colors.added, colors.foreground, "added patch lines should not be monochrome foreground text");
  assert.notEqual(colors.removed, colors.foreground, "removed patch lines should not be monochrome foreground text");
  assert.ok(actions.includes("list_stashes"));
  assert.ok(actions.includes("show_commit"));
  assert.deepEqual(errors, []);
  await page.screenshot({ path: diffScreenshot, fullPage: true, animations: "disabled" });
  console.log("Git panel browser proof passed: populated stash rows and colored commit diff.");
  console.log(`Screenshots: ${stashScreenshot}, ${diffScreenshot}`);
} finally {
  await browser?.close();
  await vite.close();
}
