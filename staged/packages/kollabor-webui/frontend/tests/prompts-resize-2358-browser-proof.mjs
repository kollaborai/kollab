// Run after `npm run build`: node tests/prompts-resize-2358-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { openVite } from "./learn-browser-acceptance.mjs";

const output = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2358-proof"));

async function main() {
  const { server, baseUrl } = await openVite();
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  try {
    fs.mkdirSync(output, { recursive: true });
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.goto(`${baseUrl}/tests/acceptance/prompts-resize-2358.html`, { waitUntil: "domcontentloaded" });
    await page.getByTestId("prompts-page").waitFor();

    for (const width of [390, 820]) {
      await page.setViewportSize({ width, height: 900 });
      assert.equal(await page.getByRole("separator", { name: "Resize roles and sections" }).isVisible(), false);
      assert.equal(await page.getByRole("separator", { name: "Resize sections and editor" }).isVisible(), false);
      await page.screenshot({ path: path.join(output, `issue-2358-prompts-${width}.png`), animations: "disabled" });
    }

    await page.setViewportSize({ width: 1280, height: 900 });
    const roles = page.getByRole("separator", { name: "Resize roles and sections" });
    const sections = page.getByRole("separator", { name: "Resize sections and editor" });
    await roles.waitFor({ state: "visible" });
    await sections.waitFor({ state: "visible" });
    const editor = page.getByTestId("prompts-editor");
    const editorBefore = await editor.boundingBox();
    assert.ok(editorBefore && editorBefore.width >= 360, "the editor must retain at least 360px at 1280px");
    const roleBounds = await roles.boundingBox();
    assert.ok(roleBounds);
    await page.mouse.move(roleBounds.x + 4, roleBounds.y + 24);
    await page.mouse.down();
    await page.mouse.move(roleBounds.x + 44, roleBounds.y + 24);
    await page.mouse.up();
    assert.equal(await roles.getAttribute("aria-valuenow"), "220", "dragging the handle updates the width");
    assert.equal(await page.evaluate(() => localStorage.getItem("kollab:prompts-roles-width:v1")), "220");
    await page.screenshot({ path: path.join(output, "issue-2358-prompts-1280.png"), animations: "disabled" });

    await page.getByRole("button", { name: "Expand editor" }).click();
    await page.getByRole("button", { name: "Restore columns" }).waitFor({ state: "visible" });
    assert.equal(await page.getByTestId("prompts-sections").isVisible(), false);
    assert.equal(await page.getByTestId("prompts-sidebar").isVisible(), false);
    const editorExpanded = await editor.boundingBox();
    assert.ok(editorExpanded && editorExpanded.width > editorBefore.width);
    await page.screenshot({ path: path.join(output, "issue-2358-prompts-1280-expanded.png"), animations: "disabled" });
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Expand editor" }).waitFor({ state: "visible" });
    assert.equal(await page.getByTestId("prompts-sections").isVisible(), true);
    assert.deepEqual(pageErrors, []);
    console.log("PASS: Prompts responsive widths, drag persistence, Expand and Escape; screenshots: issue-2358-prompts-390.png, issue-2358-prompts-820.png, issue-2358-prompts-1280.png, issue-2358-prompts-1280-expanded.png");
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
