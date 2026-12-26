// The empty chat offers ways to start, and nothing else (#3043). Gem Studio opens from Agent Settings > Appearance (#2301).
import assert from "node:assert/strict";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();
try {
  for (const [width, height] of [[390, 844], [820, 1180], [1440, 900]]) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [] }), { viewport: { width, height }, isMobile: width < 640 });
    view.page.setDefaultTimeout(120_000); // for every wait: it only ends a hang
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    const start = view.page.getByRole("button", { name: "Start Session", exact: true });
    await start.waitFor();
    assert.deepEqual(await start.locator("..").getByRole("button").allInnerTexts(), ["Start Session", "Guided Setup"], `${width}px`);
    await view.context.close();
  }
  console.log("PASS");
} finally {
  await browser.close();
  await server.close();
}
