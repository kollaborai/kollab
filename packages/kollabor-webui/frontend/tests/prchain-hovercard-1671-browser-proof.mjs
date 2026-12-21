import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-prchain-hovercard-1671"));

async function main() {
  mkdirSync(screenshotDir, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  let view;
  try {
    browser = await launchAcceptanceBrowser();
    view = await openPage(browser, baseUrl, makeFixtures({ sessions: [] }), {
      viewport: { width: 1440, height: 900 },
    });
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });

    const cards = await view.page.evaluate(async () => {
      const { MENU_CARDS } = await import("/src/components/shell/MenuHoverCard.tsx");
      return {
        hasHelp: Object.hasOwn(MENU_CARDS, "help"),
        hasPrChain: Object.hasOwn(MENU_CARDS, "prChain"),
      };
    });
    assert.equal(cards.hasHelp, true, "the live menu-card registry should still include Help");
    assert.equal(cards.hasPrChain, false, "the live menu-card registry must not include the removed PR Chain card");

    const helpTrigger = view.page.getByRole("button", { name: "Help", exact: true });
    await helpTrigger.waitFor({ state: "visible" });
    await helpTrigger.hover();
    await view.page.getByText(
      "Learn: short guides to Kollab, with the commands to run. What’s New: release notes for every version, newest first.",
      { exact: true },
    ).waitFor({ state: "visible" });
    assert.equal(await view.page.getByText("PR Chain", { exact: false }).count(), 0);

    await view.page.screenshot({
      path: path.join(screenshotDir, "prchain-hovercard-help-desktop.png"),
      fullPage: true,
      animations: "disabled",
    });
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.consoleErrors, []);
    console.log("PR Chain hover-card browser proof passed: the stale registry entry is absent and Help still opens its hover card.");
  } finally {
    await view?.context.close();
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
