// Run from this directory with `node tests/issue-2759-web-ui-look-browser-acceptance.mjs <output folder>`.
// Captures the fixed empty state and an unavailable-context session with a user message and composer.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "issue-2759-look",
  name: "Visual review",
  agent: "coder",
  identity: "local-coder",
  profile: "default",
  workspace: "/visual-review",
  external: false,
};
const SCREENSHOTS = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2759"));

async function capture(browser, baseUrl, fixtures, name, width, height) {
  const view = await openPage(browser, baseUrl, fixtures, {
    viewport: { width, height },
    reducedMotion: "reduce",
  });
  await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  view.screenshotName = name;
  return view;
}

async function save(view) {
  await fs.mkdir(SCREENSHOTS, { recursive: true });
  await view.page.screenshot({ path: path.join(SCREENSHOTS, view.screenshotName), fullPage: true });
}

async function main() {
  const { server, baseUrl } = await openVite();
  let browser;
  let views = [];
  try {
    browser = await chromium.launch({ args: process.platform === "linux" ? ["--no-sandbox"] : [] });
    const empty = await capture(browser, baseUrl, makeFixtures(), "issue-2759-empty-state.png", 1280, 820);
    views.push(empty);
    await empty.page.getByRole("button", { name: "Guided Setup", exact: true }).waitFor({ state: "visible" });
    await save(empty);

    for (const [width, height, suffix] of [
      [1280, 820, "desktop"],
      [820, 1180, "tablet"],
      [390, 844, "phone"],
    ]) {
      const session = await capture(
        browser,
        baseUrl,
        makeFixtures({
          sessions: [SESSION],
          history: [
            { role: "user", content: "A message with the updated bubble corners." },
            { role: "assistant", content: "The session composer keeps its width and spacing." },
          ],
        }),
        `issue-2759-session-chat-${suffix}.png`,
        width,
        height,
      );
      views.push(session);
      await session.page.getByText("A message with the updated bubble corners.", { exact: true }).waitFor({ state: "visible" });
      if (width === 1280) {
        const contextRow = session.page.getByRole("button", { name: "Context unavailable", exact: true });
        await contextRow.waitFor({ state: "visible" });
        assert.equal(await contextRow.getByText("Unavailable", { exact: true }).textContent(), "Unavailable");
        assert.equal(await contextRow.locator("span[title]").getAttribute("title"), "Context usage is unavailable");
      }

      const geometry = await session.page.evaluate(() => {
        const composer = document.querySelector('[data-slot="aui_composer-shell"]');
        const bubble = document.querySelector(".aui-user-message-content");
        const row = document.querySelector(".aui-composer-row");
        if (!composer || !bubble || !row) throw new Error("The composer or user message was not rendered.");
        const composerStyle = getComputedStyle(composer);
        const bubbleStyle = getComputedStyle(bubble);
        return {
          composerWidth: composer.getBoundingClientRect().width,
          composerRadius: composerStyle.borderRadius,
          composerRowGap: getComputedStyle(row).columnGap,
          bubbleRadius: bubbleStyle.borderRadius,
        };
      });
      assert.ok(geometry.composerWidth > 0);
      assert.notEqual(geometry.composerRadius, "28px");
      assert.equal(geometry.composerRowGap, "6px");
      assert.notEqual(geometry.bubbleRadius, "16px");
      await save(session);
    }
    console.log(`PASS: saved the empty-state and desktop, tablet, and phone screenshots to ${SCREENSHOTS}`);
  } finally {
    for (const view of views) await view.context.close();
    await browser?.close();
    await server.close();
  }
}

await main();
