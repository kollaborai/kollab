// The spend limit (#2168) in a real browser, phone, tablet and desktop: set it in Session Controls, see the agent pause, raise
// it from the notice, and turn it off for a model without a price. The engine is a fixture that keeps the limit it is told.
//   node tests/issue-2168-spend-limit.browser-proof.mjs [folder for pictures]
// Browser resolution: CHROME_PATH if set, else the Chrome app on macOS, else playwright's own chromium.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const pictures = process.argv[2];
if (pictures) fs.mkdirSync(pictures, { recursive: true });
const SESSION = {
  session_id: "spend-chat", name: "Spend chat", agent: "coder", identity: "local-coder", provider: "acp", profile: "claude-code", harness: "Claude Code", workspace: "/spend", external: false,
};
const history = [
  { role: "user", content: "Fix the failing checkout test", thinking: null, timestamp: "2026-12-25T10:00:00.000000", metadata: {} },
  { role: "assistant", content: "The total is rounded twice. I am changing `checkout.py` now.", thinking: null, timestamp: "2026-12-25T10:00:09.000000", metadata: {} },
];

const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();
try {
  for (const width of [390, 1440]) {
    const phone = width < 1024;
    const session = { ...SESSION, spend_limit: { limit_usd: null, used_usd: 1.2, price_known: true, paused: false } };
    const fixtures = makeFixtures({ sessions: [session], history });
    const asked = [];
    const respond = fixtures.respond;
    fixtures.respond = (route) => {
      const request = route.request();
      if (request.method() !== "PUT" || !request.url().endsWith("/sessions/spend-chat/spend-limit")) return respond(route);
      const { limit_usd: limit } = request.postDataJSON();
      asked.push(limit);
      const { used_usd: used, price_known: known } = session.spend_limit;
      session.spend_limit = { limit_usd: limit, used_usd: used, price_known: known, paused: limit !== null && (!known || used >= limit) };
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(session.spend_limit) });
    };
    const view = await openPage(browser, baseUrl, fixtures, { viewport: { width, height: width === 390 ? 844 : 1000 }, isMobile: phone });
    const { page } = view;
    const row = (label) => page.getByRole("button", { name: `Spend limit: ${label}`, exact: true });
    const notice = page.locator('[data-slot="spend-limit-notice"]');
    const button = (name) => page.getByRole("button", { name, exact: true });
    const look = async (name) => {
      await page.waitForFunction(() => document.getAnimations().every((animation) => animation.playState !== "running" || animation.effect?.getTiming().iterations === Infinity));
      const size = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
      assert.ok(size[0] <= size[1], `${width} ${name}: the page is ${size[0]} wide in a window of ${size[1]}`);
      console.log(`${width} ${name}: page=${size[0]} viewport=${size[1]}`);
      if (pictures) await page.screenshot({ path: path.join(pictures, `${name}-${width}.png`) });
    };
    const openControls = () => (phone ? button("Session Controls").click() : page.getByRole("complementary", { name: "Session Controls" }).waitFor());
    const closeControls = () => (phone ? page.keyboard.press("Escape") : undefined);

    await page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 120000 });
    await page.getByRole("button", { name: "Send Message" }).waitFor({ timeout: 120000 });
    await openControls();
    await row("Off").click();
    await look("1-choices");
    if (phone) {
      for (const name of ["$5", "Other…"]) assert.ok((await button(name).boundingBox()).height >= 44, `${width}: ${name} is too small for a finger`);
    }
    await button("$5").click();
    await row("$1.20 of $5").waitFor();
    await look("2-amount");
    await closeControls();

    session.spend_limit = { limit_usd: 5, used_usd: 5.12, price_known: true, paused: true };
    await notice.getByText("paused at its $5 limit.").waitFor();
    await look("3-paused");
    await notice.getByRole("button", { name: "Raise Limit" }).click();
    await button("Other…").click();
    await page.getByLabel("Limit in whole dollars from 1 to 1000").fill("25");
    await look("4-other");
    await page.keyboard.press("Enter");
    await row("$5.12 of $25").waitFor();
    await notice.waitFor({ state: "detached" });
    await closeControls();

    session.spend_limit = { limit_usd: 25, used_usd: 5.12, price_known: false, paused: true };
    await notice.getByText("Kollab doesn't know what this model costs.").waitFor();
    await look("5-no-price");
    await notice.getByRole("button", { name: "Turn Off Limit" }).click();
    await notice.waitFor({ state: "detached" });
    await openControls();
    assert.ok(await row("No price known").isDisabled());
    await look("6-off-no-price");

    assert.deepEqual(asked, [5, 25, null]);
    assert.deepEqual(view.pageErrors, []);
    await view.context.close();
    console.log(`ok ${width}`);
  }
  console.log("spend limit browser proof: PASS");
} finally {
  await browser.close();
  await server.close();
}
