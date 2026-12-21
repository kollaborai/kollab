// Browser proof for #2326: the small gems on Gem Studio's Eyes and Shape tiles never paint over
// their own captions. A routine's props (a yo-yo, a mug) hang below a gem, so the tiles must not
// play them. Samples each tile canvas over 120 animation frames and fails on any painted pixel under the
// caption's top edge. The whole app runs against a mocked engine.
//   node tests/gem-studio-tiles-2326.browser.mjs
import assert from "node:assert/strict";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "issue-2326-studio-tiles",
  name: "Studio tiles",
  agent: "coder",
  identity: "local-coder",
  profile: "default",
  workspace: "/studio-tiles",
  external: false,
};
const LIVE_AGENT = {
  name: "local-coder",
  agent_id: "issue-2326-studio-tiles",
  state: "idle",
  current_task: "",
  solo: false,
  project: "/studio-tiles",
};
const SIZES = [
  { width: 1440, height: 900 },
  { width: 820, height: 1180 },
];

/** Painted pixels (alpha above 60) under each tile's caption top, per tile, in one frame. */
const sample = (dialog, suffix) =>
  dialog.evaluate((node, end) => {
    const hits = {};
    for (const tile of node.querySelectorAll(`button[aria-label$="${end}"]`)) {
      const canvas = tile.querySelector("canvas");
      const caption = tile.lastElementChild;
      if (!canvas || !caption || canvas.width === 0) continue;
      const c = canvas.getBoundingClientRect();
      const t = caption.getBoundingClientRect();
      const k = canvas.height / c.height;
      const y0 = Math.max(0, Math.ceil((t.top - c.top) * k));
      const x0 = Math.max(0, Math.floor((t.left - c.left) * k));
      const x1 = Math.min(canvas.width, Math.ceil((t.right - c.left) * k));
      if (y0 >= canvas.height || x1 <= x0) continue;
      const data = canvas.getContext("2d").getImageData(x0, y0, x1 - x0, canvas.height - y0).data;
      let n = 0;
      for (let i = 3; i < data.length; i += 4) if (data[i] > 60) n += 1;
      if (n > 0) hits[tile.getAttribute("aria-label")] = n;
    }
    return hits;
  }, suffix);

/** Waits for n animation frames, so sampling follows the gems' own clock rather than a timer. */
const frames = (page, n) =>
  page.evaluate((k) => new Promise((resolve) => {
    let i = 0;
    const next = () => (++i >= k ? resolve() : requestAnimationFrame(next));
    next();
  }), n);

const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();
const failures = [];
try {
  for (const size of SIZES) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: [], liveAgents: [LIVE_AGENT] }), {
      viewport: { width: size.width, height: size.height },
    });
    const { page } = view;
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("textbox", { name: "Message input" }).waitFor({ state: "visible" });
    const settings = page.locator('[data-sidebar="footer-actions"] button[aria-label="Settings"]').first();
    if (!(await settings.isVisible().catch(() => false))) {
      const trigger = page.locator('[data-sidebar="trigger"]').first();
      await trigger.focus();
      await page.keyboard.press("Enter");
    }
    await settings.waitFor({ state: "visible", timeout: 12000 });
    await settings.focus();
    await page.keyboard.press("Enter");
    const scope = page.getByRole("group", { name: "Settings scope" });
    const agentSettings = scope.getByRole("button", { name: "Agent Settings", exact: true });
    await agentSettings.waitFor({ state: "visible", timeout: 12000 });
    await agentSettings.focus();
    await page.keyboard.press("Enter");
    const appearance = page
      .getByRole("navigation", { name: "Settings areas" })
      .getByRole("button", { name: "Appearance", exact: true });
    await appearance.waitFor({ state: "visible", timeout: 12000 });
    await appearance.focus();
    await page.keyboard.press("Enter");
    const openStudio = page.getByRole("button", { name: "Open Gem Studio", exact: true });
    await openStudio.waitFor({ state: "visible", timeout: 12000 });
    await openStudio.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", { name: "Gem Studio" });
    await dialog.waitFor({ state: "visible" });
    await dialog.getByRole("navigation", { name: "Gems" }).waitFor({ state: "visible" });
    await dialog.getByText("Season · All Gems", { exact: true }).waitFor({ state: "visible" });
    for (const [tab, suffix] of [["Eyes", " Eyes"], ["Shape", " Shape"]]) {
      await dialog.getByRole("tab", { name: tab, exact: true }).click();
      await dialog.locator(`button[aria-label$="${suffix}"]`).first().waitFor({ state: "visible" });
      const worst = {};
      for (let i = 0; i < 20; i += 1) {
        await frames(page, 6);
        for (const [label, n] of Object.entries(await sample(dialog, suffix))) worst[label] = Math.max(worst[label] ?? 0, n);
      }
      const tiles = await dialog.locator(`button[aria-label$="${suffix}"]`).count();
      console.log(`${size.width}px ${tab}: ${tiles} tiles, ${Object.keys(worst).length} painted under their caption`);
      for (const [label, n] of Object.entries(worst)) failures.push(`${size.width}px: ${label} tile painted ${n} pixels under its caption`);
    }
    failures.push(...view.pageErrors.map((e) => `${size.width}px: pageerror ${e.slice(0, 160)}`));
    await view.context.close();
  }
} finally {
  await browser.close();
  await server.close();
}
assert.deepEqual(failures, [], failures.join("\n"));
console.log("PASS: no Gem Studio tile gem paints over its caption");
