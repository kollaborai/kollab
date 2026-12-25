// Browser proof for a failed MCP connection at phone and tablet widths.
// Run: node tests/issue-3374-mcp-browser-proof.mjs <output folder>
// Saves issue-3374-mcp-390.png and issue-3374-mcp-820.png.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { openVite } from "./learn-browser-acceptance.mjs";

const output = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "issue-3374"));
fs.mkdirSync(output, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await chromium.launch({ args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  for (const width of [390, 820]) {
    const page = await browser.newPage({ viewport: { width, height: 844 }, isMobile: width === 390, hasTouch: true });
    page.on("pageerror", (error) => console.error(error));
    await page.goto(`${baseUrl}/tests/issue-3374-mcp.fixture.html`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /MCP Servers/ }).click();
    const dialog = page.getByRole("dialog", { name: "MCP Servers" });
    await dialog.getByRole("button", { name: "Connect", exact: true }).click();
    await dialog.getByText("Executable not found", { exact: true }).waitFor();
    assert.equal(await dialog.getByText("Offline", { exact: true }).count(), 1);
    await page.screenshot({ path: path.join(output, `issue-3374-mcp-${width}.png`), animations: "disabled" });
    await page.close();
  }
  console.log("MCP failure screenshots passed at 390 and 820 px");
} finally {
  await browser?.close();
  await server.close();
}
