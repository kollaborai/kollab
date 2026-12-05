// #2035: a reply that grows past the bottom of the chat must keep its newest line above the composer.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

import { makeFixtures, openPage, openVite } from "../learn-browser-acceptance.mjs";

const SESSION = {
  session_id: "chat-follow-2035",
  name: "Chat follow",
  agent: "coder",
  identity: "local-coder",
  profile: "default",
  workspace: "/chat-follow-2035",
  external: false,
};
const CONVERSATION = `conv-${SESSION.session_id}`;
const TURN = "turn-2035";
const REPLY = "reply-2035";
const LAST_LINE = "Newest line of the growing reply.";
const history = [{ role: "user", content: "Run this app locally." }];

const event = (seq, type, data) => ({ seq, conversation_uid: CONVERSATION, generation: "fixture", type, data });
const reply = (text) => ({
  id: REPLY,
  seq: 4,
  kind: "reply",
  role: "assistant",
  turn_id: TURN,
  status: "streaming",
  parts: [{ type: "text", text }],
  created_at: "2026-12-05T00:00:00Z",
});
// A running turn whose reply starts short and then grows well past any viewport used below.
const lines = Array.from({ length: 60 }, (_, index) => `Streamed paragraph ${index + 1}.`);
const growth = [
  event(3, "turn.state", { turn_id: TURN, state: "running", input_ids: [] }),
  event(4, "row.upsert", reply("The reply starts here.")),
  ...[...lines, LAST_LINE].map((line, index) => event(5 + index, "row.append", { id: REPLY, part: 0, text: `\n\n${line}` })),
];

const { server, baseUrl } = await openVite();
const browser = await chromium.launch({ headless: true });
let view;
try {
  const sizes = [
    { width: 390, height: 844, isMobile: true },
    { width: 820, height: 1180, isMobile: true },
    { width: 1280, height: 900, isMobile: false },
  ];
  for (const size of sizes) {
    const fixtures = makeFixtures({ sessions: [SESSION], history });
    // The chat opens on a snapshot, then reconnects with a cursor: the first reconnect carries the growing reply,
    // later ones stay open and quiet.
    const respond = fixtures.respond;
    let delivered = false;
    fixtures.respond = async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/stream") && url.searchParams.has("after") && !delivered) {
        delivered = true;
        return route.fulfill({
          status: 200,
          contentType: "text/event-stream",
          body: growth.map((item) => `data: ${JSON.stringify(item)}\n\n`).join(""),
        });
      }
      return respond(route);
    };
    view = await openPage(browser, baseUrl, fixtures, {
      viewport: { width: size.width, height: size.height },
      isMobile: size.isMobile,
    });
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await view.page.getByText(LAST_LINE, { exact: true }).waitFor({ state: "attached" });
    await view.page.waitForTimeout(600);

    const geometry = await view.page.evaluate((lastLine) => {
      const target = [...document.querySelectorAll("p")].find((node) => node.textContent.trim() === lastLine);
      const dock = document.querySelector('[data-slot="aui_composer-dock"]');
      const viewport = document.querySelector('[data-slot="aui_thread-viewport"]');
      const text = target.getBoundingClientRect();
      return {
        textBottom: text.bottom,
        dockTop: dock.getBoundingClientRect().top,
        overflows: viewport.scrollHeight > viewport.clientHeight,
      };
    }, LAST_LINE);
    console.log(`Chat follow ${size.width}x${size.height}: ${JSON.stringify(geometry)}`);
    assert.equal(geometry.overflows, true, `the reply fits the chat at ${size.width}px, so it proves nothing`);
    assert.ok(
      geometry.textBottom <= geometry.dockTop + 1,
      `the newest line sits under the composer at ${size.width}px (line bottom ${geometry.textBottom}, composer top ${geometry.dockTop})`,
    );
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.consoleErrors, []);
    await view.context.close();
    view = null;
  }
} finally {
  if (view) await view.context.close();
  await browser.close();
  await server.close();
}
