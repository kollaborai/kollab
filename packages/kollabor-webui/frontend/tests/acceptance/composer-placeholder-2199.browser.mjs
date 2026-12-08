// Run from the frontend: node tests/acceptance/composer-placeholder-2199.browser.mjs <output folder>
// The composer placeholder fits at phone width and keeps its agent name on desktop.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "../learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "issue-2199-composer-placeholder",
  name: "Placeholder",
  agent: "acceptance-agent",
  identity: "acceptance-agent",
  profile: "default",
  workspace: "/composer-placeholder",
  external: false,
};
const HISTORY = [{ role: "assistant", content: "Ready." }];
const SIZES = [
  { width: 390, height: 844, expected: "Message…" },
  { width: 1440, height: 1000, expected: "Message Acceptance Agent…" },
];

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-composer-placeholder-2199"));
fs.mkdirSync(outputDir, { recursive: true });

const { server, baseUrl } = await openVite({ optimizeDeps: { noDiscovery: true, include: [] } });
let browser;
try {
  browser = await launchAcceptanceBrowser();
  for (const size of SIZES) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), {
      viewport: { width: size.width, height: size.height },
      isMobile: size.width < 768,
      reducedMotion: "reduce",
    });
    try {
      await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      const input = view.page.getByRole("textbox", { name: "Message input" });
      await input.waitFor({ state: "visible" });
      const details = await input.evaluate((node) => {
        const style = getComputedStyle(node);
        const pen = document.createElement("canvas").getContext("2d");
        pen.font = style.font;
        return {
          placeholder: node.placeholder,
          textWidth: pen.measureText(node.placeholder).width,
          room: node.clientWidth - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight),
        };
      });
      await view.page.screenshot({
        path: path.join(outputDir, `composer-placeholder-2199-${size.width}.png`),
        animations: "disabled",
      });
      console.log(`Composer placeholder ${size.width}px: ${JSON.stringify(details)}`);
      assert.equal(details.placeholder, size.expected);
      if (size.width < 768) {
        assert.ok(details.textWidth <= details.room, `${size.width}px: placeholder is clipped`);
      }
      assert.deepEqual(view.pageErrors, []);
      assert.deepEqual(view.consoleErrors, []);
    } finally {
      await view.context.close();
    }
  }
} finally {
  await browser?.close();
  await server.close();
}
