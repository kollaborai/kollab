import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = process.argv[2] || path.join(os.tmpdir(), "kollab-issue-1660-proof");

async function main() {
  const { server, baseUrl } = await openVite();
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.goto(`${baseUrl}/tests/issue-1660-remote-workspace.fixture.html`, { waitUntil: "domcontentloaded" });
    const panel = page.getByRole("complementary", { name: "Session Controls", exact: true });
    const explanation = "The remote agent has not reported a working directory. Code Editor, Git, and Terminal are unavailable.";
    await panel.getByRole("status").getByText(explanation).waitFor();
    assert.equal(await panel.getByTestId("terminal-tab").count(), 0);
    await page.getByRole("button", { name: "Report remote workspace", exact: true }).click();
    await panel.getByTestId("terminal-tab").waitFor({ state: "visible" });
    await panel.getByTestId("code-tab").waitFor({ state: "visible" });
    await panel.getByTestId("git-tab").waitFor({ state: "visible" });
    await panel.getByRole("status").waitFor({ state: "hidden" });
    await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    });
    fs.mkdirSync(screenshotDir, { recursive: true });
    await page.screenshot({
      path: path.join(screenshotDir, "issue-1660-remote-agent-workspace-views.png"),
      animations: "disabled",
    });
    assert.deepEqual(pageErrors, []);
    console.log("Remote workspace sidebar proof passed; no model provider or live daemon used.");
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
