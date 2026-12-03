// Run from packages/kollabor-webui/frontend: node tests/acceptance/composer-touch-slot-1908.browser.mjs <output folder>
// On a touch screen the composer's buttons are 44 px. They must stay inside the composer row, not overlap,
// and sit level with one line of text, and an empty composer is one line tall even when its placeholder does
// not fit beside the agent's gem (#1908). Covers a 390 px touch screen and a 1440 px mouse screen,
// idle (the whole app, engine mocked) and while a turn runs (the chat-store fixture streams a running turn).
// Serves the pages with Vite; it starts no Kollab.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "../learn-browser-acceptance.mjs";
import { openChatStoreHarness, publish, row, waitForHarnessValue } from "./chat-store-browser.mjs";

const SESSION = {
  session_id: "issue-1908-composer-touch-slot",
  name: "Touch slot",
  agent: "coder",
  identity: "a-long-agent-identity-for-a-phone-composer",
  profile: "default",
  workspace: "/composer-touch-slot",
  external: false,
};
const HISTORY = [
  { role: "user", content: "Check the composer on a phone." },
  { role: "assistant", content: "Measuring it now." },
];
const SIZES = [
  { width: 390, height: 844, touch: true },
  { width: 1440, height: 1000, touch: false },
];
const CONTROLS = [
  "Add Attachment", "Start voice mode", "Stop listening", "Send message",
  "Send message while generating", "Stop generating",
];

const measure = (labels) => {
  const box = (node) => {
    const rect = node.getBoundingClientRect();
    return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, width: rect.width, height: rect.height };
  };
  const row = document.querySelector(".aui-composer-row");
  const input = document.querySelector('textarea[aria-label="Message input"]');
  const controls = labels.flatMap((label) => [...row.querySelectorAll(`[aria-label="${label}"]`)])
    .filter((node) => node.getClientRects().length && getComputedStyle(node).visibility === "visible")
    .map((node) => ({ label: node.getAttribute("aria-label"), ...box(node) }));
  return { width: innerWidth, coarse: matchMedia("(pointer: coarse)").matches, row: box(row), input: box(input), controls };
};

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-composer-touch-slot-1908"));
fs.mkdirSync(outputDir, { recursive: true });

async function check(page, size, state) {
  const where = `${size.width}px ${state}`;
  await page.getByRole("textbox", { name: "Message input" }).fill("One line");
  await page.waitForTimeout(150);
  const layout = await page.evaluate(measure, CONTROLS);
  await page.screenshot({
    path: path.join(outputDir, `composer-touch-slot-1908-${size.width}-${state}.png`),
    animations: "disabled",
  });
  console.log(`Composer geometry ${where}: ${JSON.stringify(layout)}`);

  assert.equal(layout.width, size.width, `${where}: the page lays out ${layout.width} px wide, not ${size.width} px`);
  assert.equal(layout.coarse, size.touch, `${where}: the page should ${size.touch ? "" : "not "}see a touch screen`);
  const labels = layout.controls.map((control) => control.label);
  const slotButtons = state === "running" ? ["Send message while generating", "Stop generating"] : ["Send message"];
  for (const label of slotButtons) assert.ok(labels.includes(label), `${where}: "${label}" is visible (${labels.join(", ")})`);
  for (const control of layout.controls) {
    assert.ok(
      control.left >= layout.row.left - 0.5 && control.right <= layout.row.right + 0.5
        && control.top >= layout.row.top - 0.5 && control.bottom <= layout.row.bottom + 0.5,
      `${where}: "${control.label}" leaves the composer row: ${JSON.stringify(control)} outside ${JSON.stringify(layout.row)}`,
    );
    if (size.touch) {
      assert.ok(
        control.width >= 44 && control.height >= 44,
        `${where}: "${control.label}" is ${control.width}x${control.height}, under the 44 px touch size`,
      );
    }
    const offCenter = (control.top + control.bottom) / 2 - (layout.input.top + layout.input.bottom) / 2;
    assert.ok(Math.abs(offCenter) <= 1, `${where}: one line of text sits ${offCenter} px off the center of "${control.label}"`);
  }
  const overlapping = layout.controls.flatMap((control, index) => layout.controls.slice(index + 1)
    .filter((other) => control.left < other.right && control.right > other.left
      && control.top < other.bottom && control.bottom > other.top)
    .map((other) => `${control.label} / ${other.label}`));
  assert.deepEqual(overlapping, [], `${where}: composer buttons overlap`);
}

// Idle: the whole app with a mocked engine, so the attach button and the agent's gem are beside the input.
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  for (const size of SIZES) {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), {
      viewport: { width: size.width, height: size.height },
      isMobile: size.touch,
      reducedMotion: "reduce",
    });
    try {
      await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await view.page.evaluate(() => document.documentElement.classList.add("dark"));
      const input = view.page.getByRole("textbox", { name: "Message input" });
      await input.waitFor({ state: "visible" });
      const empty = await input.evaluate((node) => {
        const style = getComputedStyle(node);
        const shown = getComputedStyle(node, "::placeholder");
        const pen = document.createElement("canvas").getContext("2d");
        pen.font = style.font;
        return {
          placeholder: node.placeholder,
          height: node.getBoundingClientRect().height,
          oneLine: Number.parseFloat(style.lineHeight) + Number.parseFloat(style.paddingTop) + Number.parseFloat(style.paddingBottom),
          textWidth: pen.measureText(node.placeholder).width,
          room: node.clientWidth - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight),
          whiteSpace: shown.whiteSpace,
          textOverflow: shown.textOverflow,
          overflow: shown.overflowX,
        };
      });
      console.log(`Empty composer ${size.width}px: ${JSON.stringify(empty)}`);
      if (size.touch) {
        assert.ok(
          empty.textWidth > empty.room,
          `${size.width}px: the placeholder (${empty.textWidth} px) must not fit its ${empty.room} px, or this proves nothing`,
        );
      }
      // WebKit also draws an ellipsis; Chromium reports text-overflow "clip" for a textarea placeholder and cuts it.
      assert.deepEqual(
        [empty.whiteSpace, empty.overflow], ["nowrap", "hidden"],
        `${size.width}px: the placeholder stays on one line and is cut at the edge`,
      );
      assert.ok(
        empty.height <= empty.oneLine + 1,
        `${size.width}px: the empty composer is ${empty.height} px tall, more than one line (${empty.oneLine} px)`,
      );
      await check(view.page, size, "idle");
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

// Running: the chat-store fixture streams a running turn, so the slot shows send and stop side by side.
for (const size of SIZES) {
  const harness = await openChatStoreHarness("live-pending-input", {
    viewport: { width: size.width, height: size.height },
    // The fixture page has no viewport meta tag, so mobile emulation would lay it out 980 px wide and scale it
    // down. Touch alone keeps the real width and still makes the pointer coarse.
    hasTouch: size.touch,
  });
  try {
    const { page } = harness;
    await publish(page, "turn.state", { turn_id: "held-turn", state: "running", input_ids: [] });
    await publish(page, "row.upsert", row({
      id: "held-reply", kind: "reply", role: "assistant", text: "Working", turnId: "held-turn", status: "running",
    }));
    await waitForHarnessValue(page, "running", "running");
    await page.getByRole("button", { name: "Stop generating" }).waitFor({ state: "visible" });
    await check(page, size, "running");
    assert.deepEqual(harness.pageErrors ?? [], []);
  } finally {
    await harness.close();
  }
}
console.log("composer touch slot 1908 browser acceptance: ok");
