// Synthetic Git responses; the fixture never contacts an agent or repository.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const screenshotDir = path.resolve(process.argv[2] ?? ".");
const vite = await createServer({ root: frontendRoot, configFile: path.join(frontendRoot, "vite.config.ts"),
  logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
let browser;
try {
  await mkdir(screenshotDir, { recursive: true });
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1000, height: 700 } });
  let gitRequests = 0;
  const actions = [];
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname === "/api/config") return route.fulfill({ json: { engine_url: origin } });
    if (url.pathname === "/sessions/fixture/code/git") {
      gitRequests += 1;
      const request = route.request().postDataJSON();
      actions.push(request.action);
      const data = request.action === "status"
        ? { branch: "main", upstream: null, ahead: 0, behind: 0, files: [] }
        : request.action === "list_branches" ? { current: "main", branches: [] } : { entries: [] };
      return route.fulfill({ json: { success: true, data } });
    }
    return route.continue();
  });

  await page.goto(`${origin}/tests/acceptance/git-background-polling.html`);
  await page.getByTitle("Changes").waitFor();
  assert.ok(gitRequests > 0);
  assert.equal(actions.includes("log"), false, "the Status tab must not load git log");
  await page.getByRole("button", { name: "Return to Chat" }).click();
  const requestsWhenHidden = gitRequests;
  await page.waitForTimeout(6000);
  assert.equal(gitRequests, requestsWhenHidden, "Git requests continued while the view was hidden");
  await page.screenshot({ path: path.join(screenshotDir, "git-background-polling-chat-hidden.png"), fullPage: true });

  const resumedRequest = page.waitForRequest((request) =>
    request.url().includes("/sessions/fixture/code/git"),
  );
  await page.getByRole("button", { name: "Open Git" }).click();
  await resumedRequest;
  assert.ok(gitRequests > requestsWhenHidden, "Git did not refresh after the view became active");
  console.log(`inactive Git view paused requests; screenshot git-background-polling-chat-hidden.png (${gitRequests} requests total)`);
} finally {
  await browser?.close();
  await vite.close();
}
