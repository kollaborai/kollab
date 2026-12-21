// Run from packages/kollabor-webui/frontend: node tests/acceptance/composer-focus-shade-3046.browser.mjs <output folder>
// The focused composer input must not paint the global focus shade (a square patch inside the rounded composer);
// the composer shell shades instead, so focus stays visible. Covers 390 px (touch), 820 px and 1440 px, dark and light.
// Serves the pages with Vite and mocks the engine; it starts no Kollab.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "../learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "issue-3046-composer-focus-shade",
  name: "Focus shade",
  agent: "coder",
  identity: "koordinator",
  profile: "default",
  workspace: "/composer-focus-shade",
  external: false,
};
const SIZES = [
  { width: 390, height: 844, touch: true },
  { width: 820, height: 1000, touch: false },
  { width: 1440, height: 1000, touch: false },
];
const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-composer-focus-shade-3046"));
fs.mkdirSync(outputDir, { recursive: true });

const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  for (const size of SIZES) {
    for (const theme of ["dark", "light"]) {
      const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: [] }), {
        viewport: { width: size.width, height: size.height },
        isMobile: size.touch,
        reducedMotion: "reduce",
      });
      const where = `${size.width}px ${theme}`;
      try {
        await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
        await view.page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
        const input = view.page.getByRole("textbox", { name: "Message input" });
        await input.waitFor({ state: "visible" });
        const shellColor = () => view.page.evaluate(
          () => getComputedStyle(document.querySelector('[data-slot="aui_composer-shell"]')).backgroundColor,
        );
        await view.page.evaluate(() => document.activeElement?.blur());
        await view.page.waitForTimeout(400);
        const unfocused = await shellColor();
        await input.focus();
        await view.page.waitForTimeout(400);
        const focused = await input.evaluate((node) => ({
          focused: document.activeElement === node,
          boxShadow: getComputedStyle(node).boxShadow,
          background: getComputedStyle(node).backgroundColor,
        }));
        const shell = await shellColor();
        console.log(`Focused composer ${where}: ${JSON.stringify({ ...focused, unfocusedShell: unfocused, focusedShell: shell })}`);
        await view.page.screenshot({
          path: path.join(outputDir, `composer-focus-shade-3046-${size.width}-${theme}.png`),
          animations: "disabled",
        });
        assert.ok(focused.focused, `${where}: the input has focus`);
        assert.equal(focused.boxShadow, "none", `${where}: the focused input paints no shade of its own`);
        assert.notEqual(shell, unfocused, `${where}: the composer shell shades on focus, so focus stays visible`);
        assert.deepEqual(view.pageErrors, []);
      } finally {
        await view.context.close();
      }
    }
  }
} finally {
  await browser?.close();
  await server.close();
}
console.log("composer focus shade 3046 browser acceptance: ok");
