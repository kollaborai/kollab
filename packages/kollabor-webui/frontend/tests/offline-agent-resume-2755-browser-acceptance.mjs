import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "..");
const outputDir = path.resolve(process.argv[2] ?? path.join(frontendRoot, "artifacts"));

async function main() {
  const fixtures = makeFixtures({
    offline: [{
      identity: "lapis",
      display_name: "Lapis",
      workspace: "/learn-demo",
      last_ran: 1_760_000_000,
      conversation_id: "saved-conversation",
    }],
    history: [
      { role: "user", content: "What did we decide before the restart?" },
      { role: "assistant", content: "We decided to keep the existing plan." },
    ],
  });
  const { server, baseUrl } = await openVite();
  let browser;
  try {
    browser = await chromium.launch({
      ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
      args: process.platform === "linux" ? ["--no-sandbox"] : [],
    });
    const view = await openPage(browser, baseUrl, fixtures, {
      viewport: { width: 1440, height: 900 },
    });
    try {
      await view.page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded", timeout: 120_000 });
      const offline = view.page.locator('[data-testid="offline-lapis"]');
      await offline.waitFor({ state: "visible" });
      await offline.click();
      await view.page.getByText("We decided to keep the existing plan.").waitFor({ state: "visible" });
      assert.equal(fixtures.createPayload()?.resume_conversation_id, "saved-conversation");
      fs.mkdirSync(outputDir, { recursive: true });
      const screenshot = path.join(outputDir, "offline-agent-reopened-chat.png");
      await view.page.screenshot({ path: screenshot, animations: "disabled" });
      console.log(`offline agent resumed saved conversation; screenshot: ${screenshot}`);
      assert.deepEqual(view.pageErrors, [], view.pageErrors.join(" | "));
    } finally {
      await view.context.close();
    }
  } finally {
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
