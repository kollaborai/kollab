import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const { server, baseUrl } = await openVite();
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
try {
  const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [] }), {
    viewport: { width: 390, height: 844 },
    isMobile: true,
  });
  try {
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 120_000 });
    const openStudio = view.page.getByRole("button", { name: "Open Gem Studio", exact: true });
    await openStudio.waitFor({ state: "visible", timeout: 12_000 });
    await openStudio.click();
    const dialog = view.page.getByRole("dialog", { name: "Gem Studio" });
    await dialog.waitFor({ state: "visible", timeout: 12_000 });
    await dialog.getByRole("navigation", { name: "Gems" }).waitFor({ state: "visible", timeout: 12_000 });
    await dialog.getByText("Season · All Gems", { exact: true }).waitFor({ state: "visible", timeout: 12_000 });
  } finally {
    await view.context.close();
  }
} finally {
  await browser.close();
  await server.close();
}
console.log("sessionless Gem Studio: PASS");
