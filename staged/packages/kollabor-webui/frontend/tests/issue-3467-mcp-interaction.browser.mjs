// MCP interaction controls in the actual chat shell, using an offline engine fixture.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { makeFixtures, openPage, openVite, launchAcceptanceBrowser } from "./learn-browser-acceptance.mjs";

const output = await mkdtemp(path.join(os.tmpdir(), "k3467-interaction-ui-"));
const session = { session_id: "demo", name: "Demo", agent: "coder", identity: "local-coder", profile: "default", workspace: "/demo", external: false };
const id = "a".repeat(32);
let pending = [{ id, server: "docs", mode: "form", message: "Choose a display name", schema: {
  type: "object", properties: { name: { type: "string", title: "Display name", default: "Ada" } }, required: ["name"],
} }];
const answers = [];
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [session] }));
  try {
    const { page } = view;
    await page.addInitScript(() => { window.__openedLinks = []; window.open = (...args) => { window.__openedLinks.push(args); return null; }; });
    await page.route((url) => /\/sessions\/demo\/mcp\/.*interactions/.test(url.pathname), async (route) => {
      if (route.request().method() === "GET") return route.fulfill({ status: 200, json: { requests: pending } });
      answers.push(route.request().postDataJSON());
      pending = [];
      return route.fulfill({ status: 200, json: { ok: true } });
    });
    await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
    const card = page.getByRole("region", { name: "MCP server request" });
    await card.getByText("Choose a display name").waitFor({ timeout: 15000 });
    const composer = page.getByRole("textbox", { name: "Message input" });
    await composer.fill("draft survives");
    for (const theme of ["dark", "light"]) for (const width of [390, 820, 1440]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await page.evaluate(async () => { await document.fonts.ready; await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))); });
      const geometry = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: innerWidth }));
      assert.ok(geometry.page <= geometry.viewport + 1, `${theme} ${width} overflows horizontally`);
      await page.screenshot({ path: path.join(output, `form-${theme}-${width}.png`), animations: "disabled" });
    }
    await card.getByRole("button", { name: "Submit" }).click();
    assert.deepEqual(answers[0], { action: "accept", content: { name: "Ada" } });
    assert.equal(await composer.inputValue(), "draft survives");
    pending = [{ id: "b".repeat(32), server: "docs", mode: "url", message: "Continue externally", url: "https://identity.example/authorize?fixture=1" }];
    await card.getByText("Continue externally").waitFor({ timeout: 10000 });
    assert.equal(await page.evaluate(() => window.__openedLinks.length), 0);
    assert.equal(await card.getByRole("button", { name: "Continue", exact: true }).isDisabled(), true);
    await card.getByRole("button", { name: "Open Link" }).click();
    assert.deepEqual(await page.evaluate(() => window.__openedLinks), [["https://identity.example/authorize?fixture=1", "_blank", "noopener,noreferrer"]]);
    await card.getByRole("button", { name: "Continue", exact: true }).click();
    assert.deepEqual(answers[1], { action: "accept", content: null });
    assert.equal(await composer.inputValue(), "draft survives");
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    console.log(`Interaction browser proof passed; screenshots: ${output}`);
  } finally { await view.context.close(); }
} finally {
  if (browser) await browser.close();
  await server.close();
}
