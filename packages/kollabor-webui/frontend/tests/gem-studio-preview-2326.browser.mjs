// Browser proof for #2326: in the Gem Studio, the preview gem's drawing area (its canvas, which
// leaves room for props a routine hangs below the gem, such as a yo-yo) ends above the agent's name,
// so no prop is drawn over it. The whole app runs against a mocked engine.
//   node tests/gem-studio-preview-2326.browser.mjs
import assert from "node:assert/strict";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "issue-2326-studio-preview",
  name: "Studio preview",
  agent: "coder",
  identity: "coder-studio-preview",
  profile: "default",
  workspace: "/studio-preview",
  external: false,
};
const SIZES = [
  { width: 1440, height: 900, touch: false },
  { width: 390, height: 844, touch: true },
];

const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();
const failures = [];
try {
  for (const size of SIZES) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: [] }), {
      viewport: { width: size.width, height: size.height },
      isMobile: size.touch,
    });
    const { page } = view;
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("textbox", { name: "Message input" }).waitFor({ state: "visible" });
    const studio = page.getByRole("button", { name: "Gem Studio" });
    if (!(await studio.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    await studio.click();
    const dialog = page.getByRole("dialog").last();
    await dialog.waitFor({ state: "visible" });
    await dialog.locator("p.text-lg").waitFor({ state: "visible" });
    await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] canvas')].some((c) => c.width > 0));
    const geometry = await dialog.evaluate((node) => {
      const name = node.querySelector("p.text-lg").getBoundingClientRect();
      const preview = [...node.querySelectorAll("canvas")]
        .map((c) => c.getBoundingClientRect())
        .sort((a, b) => b.width - a.width)[0];
      return { nameTop: name.top, drawingBottom: preview.bottom };
    });
    console.log(`${size.width}px: drawing area ends at ${geometry.drawingBottom}, name starts at ${geometry.nameTop}`);
    if (geometry.drawingBottom > geometry.nameTop + 0.5) {
      failures.push(`${size.width}px: the preview gem can draw ${Math.round(geometry.drawingBottom - geometry.nameTop)}px over the name`);
    }
    failures.push(...view.pageErrors.map((e) => `${size.width}px: pageerror ${e.slice(0, 160)}`));
    await view.context.close();
  }
} finally {
  await browser.close();
  await server.close();
}
assert.deepEqual(failures, [], failures.join("\n"));
console.log("PASS: the Gem Studio preview never draws over the agent's name");
