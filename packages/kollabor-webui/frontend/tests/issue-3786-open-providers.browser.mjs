// Build: npm run build. Usage: node tests/issue-3786-open-providers.browser.mjs <output folder | --no-screenshots>
// Uses a synthetic engine and saves the notice at 1440, 820 and 390 pixels in both themes.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, pickModel } from "./learn-browser-acceptance.mjs";

const output = process.argv[2] === "--no-screenshots" ? undefined : process.argv[2];
if (!output && process.argv[2] !== "--no-screenshots") throw new Error("Provide an output folder or --no-screenshots");
if (output) await fs.mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  {
    const fixtures = makeFixtures();
    const respond = fixtures.respond;
    let failures = 2;
    fixtures.respond = async (route) => {
      const url = new URL(route.request().url());
      if (route.request().method() === "POST" && url.pathname.endsWith("/profile") && failures-- > 0) {
        return route.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify({ detail: "The adapter is missing. Open Providers to install it.", code: "adapter_not_found", adapter: "codex" }) });
      }
      return respond(route);
    };
    const view = await openPage(browser, baseUrl, fixtures, { viewport: { width: 1440, height: 900 } });
    const { page } = view;
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.getByTestId("new-session-options").click();
    await page.locator("#new-session-model").click();
    await pickModel(page, "review", /claude-haiku/);
    await page.getByRole("button", { name: "Start Session", exact: true }).last().click();
    const notice = page.getByRole("alert").filter({ hasText: "Couldn't switch to claude-haiku" });
    await notice.getByRole("button", { name: "Open Providers", exact: true }).waitFor({ state: "visible", timeout: 60_000 });
    await notice.getByRole("button", { name: "Try Again", exact: true }).click();
    await notice.getByRole("button", { name: "Trying…", exact: true }).waitFor({ state: "hidden" });
    await notice.getByRole("button", { name: "Open Providers", exact: true }).waitFor({ state: "visible" });
    for (const width of [1440, 820, 390]) for (const theme of ["light", "dark"]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await notice.getByRole("button", { name: "Open Providers", exact: true }).waitFor({ state: "visible" });
      if (width === 390) {
        const message = await notice.locator(":scope > span").first().boundingBox();
        const tryAgain = await notice.getByRole("button", { name: "Try Again", exact: true }).boundingBox();
        const providers = await notice.getByRole("button", { name: "Open Providers", exact: true }).boundingBox();
        const dismiss = await notice.getByRole("button", { name: "Dismiss", exact: true }).boundingBox();
        assert.ok(
          message && tryAgain && providers && tryAgain.y >= message.y + message.height && providers.y >= message.y + message.height,
          `At 390px in ${theme} mode, notice actions should be below the full explanatory message`,
        );
        assert.ok(
          tryAgain && providers && dismiss && Math.abs(dismiss.y - tryAgain.y) < 1 && dismiss.x > providers.x,
          `At 390px in ${theme} mode, Dismiss should stay aligned with the notice actions`,
        );
      }
      if (output) await page.screenshot({ path: path.join(output, `issue-3786-${width}-${theme}.png`), animations: "disabled" });
    }
    await notice.getByRole("button", { name: "Open Providers", exact: true }).click();
    await page.getByRole("tabpanel", { name: "Providers", exact: true }).waitFor({ state: "visible" });
    assert.deepEqual(view.pageErrors, []);
    await view.context.close();
  }
  const ordinary = await openPage(browser, baseUrl, makeFixtures({ pickFails: 1 }));
  await ordinary.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await ordinary.page.getByTestId("new-session-options").click();
  await ordinary.page.locator("#new-session-model").click();
  await pickModel(ordinary.page, "review", /claude-haiku/);
  await ordinary.page.getByRole("button", { name: "Start Session", exact: true }).last().click();
  const otherNotice = ordinary.page.getByRole("alert").filter({ hasText: "Couldn't switch to claude-haiku" });
  await otherNotice.getByRole("button", { name: "Try Again", exact: true }).waitFor({ state: "visible", timeout: 60_000 });
  assert.equal(await otherNotice.getByRole("button", { name: "Open Providers", exact: true }).count(), 0);
  await otherNotice.getByRole("button", { name: "Try Again", exact: true }).click();
  await otherNotice.waitFor({ state: "hidden" });
  await ordinary.context.close();
  console.log(`Issue 3786 browser proof passed${output ? ": six screenshots" : ": narrow layout checks"} and ordinary failure`);
} finally {
  await browser?.close();
  await server.close();
}
