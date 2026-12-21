import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = process.argv[2] || path.join(os.tmpdir(), "kollab-issue-1680-proof");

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
    await page.goto(`${baseUrl}/tests/issue-1680-who-is-online.fixture.html`, { waitUntil: "domcontentloaded" });
    const panel = page.getByRole("complementary", { name: "Session Controls", exact: true });
    await panel.getByRole("button", { name: "MCP Servers" }).waitFor({ state: "visible" });
    await panel.getByRole("button", { name: "Settings" }).waitFor({ state: "visible" });
    assert.equal(await panel.getByText("Who Is Online", { exact: true }).count(), 0);
    assert.equal(await panel.getByText("Refresh Agents", { exact: true }).count(), 0);
    await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    });
    fs.mkdirSync(screenshotDir, { recursive: true });
    await page.screenshot({
      path: path.join(screenshotDir, "issue-1680-session-controls.png"),
      animations: "disabled",
    });
    assert.deepEqual(pageErrors, []);
    console.log("Session controls proof passed; no model provider, agent, or daemon used. Screenshot: issue-1680-session-controls.png");
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
