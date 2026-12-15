import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const { server, baseUrl } = await openVite();
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
try {
  for (const width of [390, 820, 1280]) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [] }), {
      viewport: { width, height: 844 },
      isMobile: width === 390,
    });
    try {
      await view.page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 120_000 });
      await view.page.getByRole("button", { name: "Start Session", exact: true }).waitFor({ state: "visible", timeout: 12000 });
      await view.page.getByRole("button", { name: "Guided Setup", exact: true }).waitFor({ state: "visible", timeout: 12000 });
      assert.equal(await view.page.getByRole("button", { name: "Open Gem Studio", exact: true }).count(), 0);
    } finally {
      await view.context.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
console.log("sessionless home navigation: PASS");
