// Run after `npm run build`: node tests/file-tree-root-first-2141-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const workspace = "/home/user/project";
const output = path.resolve(process.argv[2] ?? "dist/file-tree-root-first-proof");
await fs.mkdir(output, { recursive: true });

const { server, baseUrl } = await openVite();
let browser;
let releaseTreeResponse;
let markTreeRequestStarted;
let treeRequests = 0;
const treeRequestStarted = new Promise((resolve) => {
  markTreeRequestStarted = resolve;
});
const treeResponseGate = new Promise((resolve) => {
  releaseTreeResponse = resolve;
});
const listedPaths = [];
let treePending = false;
let treeCompleted = false;

try {
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 460, height: 720 }, deviceScaleFactor: 1 });
  await page.route("**/api/config", (route) => route.fulfill({ status: 404, body: "" }));
  await page.route("**/sessions/*/code/fs/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/fs/list")) {
      const folder = url.searchParams.get("path");
      listedPaths.push(folder);
      assert.equal(folder, workspace, "the mount should list only the workspace root before the full tree arrives");
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            path: workspace,
            parent: "/home/user",
            entries: [
              { name: "src", path: `${workspace}/src`, type: "dir" },
              { name: "README.md", path: `${workspace}/README.md`, type: "file" },
            ],
            next: null,
          },
        }),
      });
    }
    if (url.pathname.endsWith("/fs/tree")) {
      treeRequests += 1;
      treePending = true;
      markTreeRequestStarted();
      await treeResponseGate;
      treePending = false;
      treeCompleted = true;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { tree: [] } }),
      });
    }
    if (url.pathname.endsWith("/fs/git-status")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ success: true, data: { status: {} } }),
      });
    }
    return route.continue();
  });

  await page.goto(`${baseUrl}/tests/acceptance/file-tree-root-first-2141.html`, { waitUntil: "commit" });
  const folder = page.locator(`[data-file-row-id="${workspace}/src"]`);
  const file = page.locator(`[data-file-row-id="${workspace}/README.md"]`);
  await Promise.all([treeRequestStarted, folder.waitFor(), file.waitFor()]);

  assert.deepEqual(listedPaths, [workspace], "the root listing should be requested once");
  assert.equal(treeRequests, 1, "the full tree should be requested once");
  assert.equal(treePending, true, "the screenshot must be captured while fs/tree is still pending");
  assert.equal(treeCompleted, false, "fs/tree must not have completed before capture");
  assert.equal(await folder.count(), 1);
  assert.equal(await file.count(), 1);

  await page.screenshot({
    path: path.join(output, "file-tree-root-first-2141.png"),
    fullPage: true,
    animations: "disabled",
  });
  console.log("PASS: root folder and file rows render while fs/tree is pending; screenshot file-tree-root-first-2141.png");
} finally {
  releaseTreeResponse();
  if (browser) await browser.close();
  await server.close();
}
