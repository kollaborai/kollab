// Run with: node tests/issue-1517-large-workspace-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const output = path.resolve(process.argv[2] ?? "dist/issue-1517-proof");
await fs.mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 460, height: 720 }, deviceScaleFactor: 1 });
  await page.route("**/api/config", (route) => route.fulfill({ status: 404, body: "" }));
  await page.route("**/sessions/*/code/fs/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/fs/tree")) {
      return route.fulfill({ status: 413, contentType: "application/json", body: JSON.stringify({
        success: false, error: { code: "tree_too_large", message: "too large" },
      }) });
    }
    if (url.pathname.endsWith("/fs/git-status")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ success: true, data: { status: {} } }) });
    }
    if (url.pathname.endsWith("/fs/list")) {
      const folder = url.searchParams.get("path");
      const data = folder === "/home/user"
        ? { path: folder, parent: folder, entries: [{ name: "project", path: `${folder}/project`, type: "dir" }], next: null }
        : { path: folder, parent: "/home/user", entries: [
          { name: "src", path: `${folder}/src`, type: "dir" },
          { name: "main.ts", path: `${folder}/main.ts`, type: "file" },
        ], next: "next-page" };
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ success: true, data }) });
    }
    return route.continue();
  });

  await page.goto(`${baseUrl}/tests/acceptance/issue-1517-large-workspace.html`);
  const folder = page.locator('[data-file-row-id="/home/user/project"]');
  await folder.waitFor();
  assert.equal(await page.getByText("Large folder: browse one folder at a time").count(), 0);
  await folder.click();
  await page.locator('[data-file-row-id="/home/user/project/main.ts"]').waitFor();
  assert.equal(await page.locator('[data-file-row-id="/home/user/project"] svg').count(), 1);
  await page.screenshot({ path: path.join(output, "issue-1517-large-workspace.png"), fullPage: true, animations: "disabled" });
  console.log("PASS: large workspace renders expandable file tree; screenshot issue-1517-large-workspace.png");
} finally {
  if (browser) await browser.close();
  await server.close();
}
