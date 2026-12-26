// Run from the frontend folder: node tests/phonelink-store-slow-tap-3693-browser-proof.mjs [screenshot-directory]
// CHROME_PATH optionally selects a Chromium executable.
// Opens a real 390 px frontend session, holds a touch still past drag lift, and captures the selected chat (#3693).
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite, streamSnapshot } from "./learn-browser-acceptance.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const screenshotDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-3693-browser-proof"));
const screenshot = path.join(screenshotDir, "3693-held-touch-chat-390.png");
const targetSessionId = "slow-tap-target";
const chatText = "This chat opened from a held touch.";
const sessions = [
  {
    session_id: targetSessionId,
    name: "Held touch chat",
    identity: "held-touch",
    agent: "coder",
    active: true,
    workspace: "/slow-tap-proof",
  },
  {
    session_id: "slow-tap-current",
    name: "Current chat",
    identity: "current-agent",
    agent: "coder",
    active: true,
    workspace: "/slow-tap-proof",
  },
];
const poolEntries = [
  {
    name: "held-touch",
    identity: "held-touch",
    display_name: "Held Touch Agent",
    avatar: { kind: "gem" },
    agent: "coder",
    available: true,
    active: true,
    pool: true,
  },
  {
    name: "current-agent",
    identity: "current-agent",
    display_name: "Current Agent",
    avatar: { kind: "gem" },
    agent: "coder",
    available: true,
    active: true,
    pool: true,
  },
];
const fixtures = makeFixtures({ sessions, poolEntries });
const { server, baseUrl } = await openVite();
let browser;

try {
  await mkdir(screenshotDir, { recursive: true });
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const view = await openPage(browser, baseUrl, fixtures, {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    reducedMotion: "reduce",
  });
  const { context, page, pageErrors } = view;
  let targetStreamRequested = false;
  await page.route(`**/sessions/${targetSessionId}/stream*`, (route) => {
    targetStreamRequested = true;
    const event = streamSnapshot(targetSessionId, [{ role: "assistant", content: chatText }]);
    return route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `data: ${JSON.stringify(event)}\n\n`,
    });
  });

  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Toggle Sidebar", exact: true }).waitFor();
  await page.getByRole("button", { name: "Toggle Sidebar", exact: true }).click();
  const target = page.locator('[data-sidebar="sidebar"][data-mobile="true"] [data-dock-key][aria-label="Held Touch Agent"]');
  await target.waitFor({ state: "visible" });
  await page.waitForFunction(() => document.getAnimations().every((animation) =>
    animation.playState !== "running" || animation.effect?.getTiming().iterations === Infinity));

  const box = await target.boundingBox();
  assert.ok(box, "the target agent must have a touchable row in the phone sidebar");
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  const finger = await context.newCDPSession(page);
  const send = (type) => finger.send("Input.dispatchTouchEvent", {
    type,
    touchPoints: type === "touchEnd" ? [] : [{ x, y }],
  });

  await send("touchStart");
  await page.locator("body > [data-sidebar-agent-row]").waitFor({ state: "visible" });
  await page.waitForTimeout(250);
  await send("touchEnd");

  await page.getByText(chatText, { exact: true }).waitFor({ state: "visible" });
  await page.waitForFunction(() => document.getAnimations().every((animation) =>
    animation.playState !== "running" || animation.effect?.getTiming().iterations === Infinity));
  assert.ok(targetStreamRequested, "the held touch must open the target session stream");
  assert.deepEqual(pageErrors, [], `the phone page raised a browser error: ${pageErrors.join("; ")}`);
  await page.screenshot({ path: screenshot, animations: "disabled" });
  console.log(`PASS: stationary touch opened the target chat; screenshot: ${screenshot}`);
} finally {
  await browser?.close();
  await server.close();
}
