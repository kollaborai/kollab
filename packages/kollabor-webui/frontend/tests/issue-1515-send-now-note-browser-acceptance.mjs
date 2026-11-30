// Browser proof for the queued Send Now note (#1515). A Send Now the daemon refuses shows its reason
// under the held message. That reason must stay inside the message row at phone and tablet widths,
// instead of clipping after the first wrapped line. Run from the frontend folder:
//   node tests/issue-1515-send-now-note-browser-acceptance.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(
  process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-1515-send-now-note"),
);
const REASON = "Queue dispatch is unavailable; the message remains queued.";
const captures = [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
];

async function main() {
  fs.mkdirSync(outputDir, { recursive: true });
  const { server, baseUrl } = await openVite();
  let browser;
  try {
    browser = await launchAcceptanceBrowser();
    const failures = [];
    for (const capture of captures) {
      const context = await browser.newContext({
        viewport: { width: capture.width, height: capture.height },
        deviceScaleFactor: 1,
        isMobile: true,
        hasTouch: true,
      });
      const page = await context.newPage();
      const pageErrors = [];
      const failedResponses = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      page.on("response", (response) => {
        if (!response.ok()) failedResponses.push(`${response.status()} ${new URL(response.url()).pathname}`);
      });
      await page.goto(`${baseUrl}/tests/issue-1515-send-now-note.fixture.html`, {
        waitUntil: "domcontentloaded",
      });

      const sendNow = page.getByRole("button", { name: "Send Now", exact: true });
      await sendNow.waitFor({ state: "visible", timeout: 20_000 }).catch((error) => {
        throw new Error(
          `Send Now never rendered (${[...pageErrors, ...failedResponses].join("; ") || "no page error or failed response"}): ${error.message.split("\n")[0]}`,
        );
      });
      await sendNow.click();
      const alert = page.getByRole("alert");
      await alert.waitFor({ state: "visible" });
      assert.equal((await alert.textContent())?.trim(), REASON);
      await page.screenshot({ path: path.join(outputDir, `send-now-note-${capture.width}.png`) });

      // The thread's message row clips what hangs outside its box, so the whole reason must end
      // inside that box. A fixed-height note row fails here once the reason wraps.
      const { alertBottom, rowBottom } = await alert.evaluate((node) => ({
        alertBottom: node.getBoundingClientRect().bottom,
        rowBottom: node.closest("[data-chat-row-id]").getBoundingClientRect().bottom,
      }));
      const overflow = alertBottom - rowBottom;
      if (overflow > 0.5) {
        failures.push(
          `${capture.width}px: the Send Now reason ends ${overflow.toFixed(1)}px below its message row, so it is clipped`,
        );
      }
      assert.deepEqual(pageErrors, []);
      await context.close();
    }
    assert.equal(failures.length, 0, failures.join("\n"));
    console.log(
      `queued Send Now note keeps its full reason inside the message row at ${captures.map((c) => `${c.width}px`).join(" and ")}; screenshots in ${outputDir}`,
    );
  } finally {
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
