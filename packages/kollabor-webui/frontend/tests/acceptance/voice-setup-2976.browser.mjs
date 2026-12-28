// Run from packages/kollabor-webui/frontend: node tests/acceptance/voice-setup-2976.browser.mjs <output folder>
// The computer's voice setup (#2976): the whole app with a pretend engine at 1280, 820 and 390 px. The first press of
// the microphone opens the page in Settings, and the ring at the top right shows how far the download is on every
// screen, pauses it, says what stopped it and starts the first talk. Set VOICE_THEME=light for light pictures.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, streamSnapshot } from "../learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-voice-setup-2976"));
fs.mkdirSync(outputDir, { recursive: true });
const theme = process.env.VOICE_THEME ?? "dark";
const SESSION = {
  session_id: "issue-2976-voice", name: "Sapphire", agent: "coder", identity: "sapphire", profile: "default",
  workspace: "/shop", external: false,
};
const HISTORY = [
  { role: "user", content: "Take a look at the cart total." },
  { role: "assistant", content: "Done. It adds up the items, takes off one discount and adds the tax." },
];
const SIZES = [
  { width: 1280, height: 800, touch: false },
  { width: 820, height: 1100, touch: false },
  { width: 390, height: 844, touch: true },
];
const RUNNING = {
  state: "running", problem: null, downloaded: 2.2e9, total: 5.03e9, seconds_left: 230, computer: "devbox", voice: "Carter",
  parts: {
    support: { downloaded: 0.4e9, total: 0.5e9 },
    hearing: { downloaded: 1.0e9, total: 2.5e9 },
    speaking: { downloaded: 0.8e9, total: 2.03e9 },
  },
};
const NEEDED = {
  ...RUNNING, state: "needed", downloaded: 0, seconds_left: null,
  parts: Object.fromEntries(Object.entries(RUNNING.parts).map(([name, part]) => [name, { ...part, downloaded: 0 }])),
};

/** In the page: the engine's voice setup, in the test's hands. */
function pretend({ snapshot, needed, running }) {
  const setup = { now: needed, calls: [] };
  window.__setup = setup;
  const network = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
    const method = init?.method ?? "GET";
    const [, step] = /\/voice\/setup(?:\/(\w+))?$/.exec(pathname) ?? [null, null];
    if (/\/voice\/setup/.test(pathname)) {
      if (step) setup.calls.push(step);
      if (step === "start") setup.now = { ...running, voice: setup.now.voice };
      if (step === "pause") setup.now = { ...setup.now, state: "paused", seconds_left: null };
      if (step === "voice") setup.now = { ...setup.now, voice: JSON.parse(init.body).voice };
      return Response.json(setup.now);
    }
    if (/\/sessions\/[^/]+\/voice$/.test(pathname) && method === "POST") {
      setup.calls.push("talk");
      return Response.json({ detail: "Voice stopped.", message: "Voice stopped." }, { status: 200 });
    }
    // The microphone only shows where the agent has /voice.
    if (/\/sessions\/[^/]+\/commands$/.test(pathname)) {
      return Response.json({ commands: [{ name: "voice", description: "Talk to the agent.", enabled: true }] });
    }
    if (/\/sessions\/[^/]+\/stream$/.test(pathname)) {
      const text = new TextEncoder();
      return new Response(new ReadableStream({ start: (stream) => stream.enqueue(text.encode(`data: ${JSON.stringify(snapshot)}\n\n`)) }),
        { headers: { "Content-Type": "text/event-stream" } });
    }
    return network(input, init);
  };
}

const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  await Promise.all(SIZES.map(async (size) => {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), {
      viewport: { width: size.width, height: size.height }, isMobile: size.touch, reducedMotion: "reduce",
    });
    const { page } = view;
    const where = `${size.width} px`;
    await view.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY), needed: NEEDED, running: RUNNING });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const ring = page.getByTestId("voice-setup-ring").filter({ visible: true });
    const card = page.locator("[data-slot=popover-content]");
    const engine = (now) => page.evaluate((next) => { window.__setup.now = { ...window.__setup.now, ...next }; }, now);
    const calls = () => page.evaluate(() => window.__setup.calls.splice(0));
    const still = () => page.evaluate(() => Promise.all(document.getAnimations()
      .filter((one) => one.effect?.getComputedTiming().endTime !== Infinity).map((one) => one.finished.catch(() => null))));
    const shoot = async (name) => {
      await still();
      const at = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, width: innerWidth }));
      assert.equal(at.page, at.width, `${where}, ${name}: the page does not scroll sideways`);
      await page.screenshot({ path: path.join(outputDir, `${name}-${size.width}${theme === "light" ? "-light" : ""}.png`) });
    };
    // Settings and the card slide in, so this waits until the thing stands where a person can press it.
    const inside = async (thing, what) => {
      await page.waitForFunction(([one, width, height]) => {
        const box = one.getBoundingClientRect();
        return box.width > 0 && box.left >= 0 && box.top >= 0 && box.right <= width + 0.5 && box.bottom <= height + 0.5;
      }, [await thing.elementHandle(), size.width, size.height]).catch(() => assert.fail(`${where}: ${what} is on the screen`));
      return thing.boundingBox();
    };

    try {
      await page.clock.install();
      await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await button("Talk").waitFor();
      await page.getByText("adds the tax").waitFor();
      assert.equal(await ring.count(), 0, `${where}: no ring before somebody wants voice`);

      // The first press opens the page, and the download runs already.
      await button("Talk").click();
      await page.getByRole("heading", { name: "Set Up Voice" }).waitFor();
      await page.getByText("2.2 of 5.0 GB").waitFor();
      assert.deepEqual(await calls(), ["start"]);
      await inside(button("Close").last(), "Close");
      await page.locator("canvas[aria-label], canvas").last().waitFor();
      await page.waitForTimeout(600); // the face is drawn a moment later
      assert.equal(await page.locator("[data-mascot-spot=voice-setup]").getAttribute("data-gem"), "sapphire", `${where}: the chat's own agent speaks`);
      await shoot("1-setup");
      await button("Emma").click();
      await page.getByText("This is how I sound. What are we building today?").waitFor();
      assert.deepEqual(await calls(), ["voice"]);
      assert.equal(await button("Emma").getAttribute("aria-pressed"), "true");
      await shoot("2-plays");
      if (size.touch) {
        for (const name of ["Emma", "Samuel"]) assert.ok((await button(name).boundingBox()).height >= 44, `${where}: ${name} is big enough for a finger`);
        await page.getByText("The X turns voice off.").scrollIntoViewIfNeeded();
        await shoot("3-how-it-works");
      }

      // Closed with the X, beside which the card opens: it still goes by itself.
      const corner = await button("Close").evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).map(({ x, y }) => ({ x, y })));
      await button("Close").nth(corner.indexOf([...corner].sort((a, b) => a.y - b.y)[0])).click();
      await card.getByText("Setting Up Voice").waitFor();
      await page.mouse.move(1, size.height / 2); // on a phone the ring is where the X was
      await card.waitFor({ state: "detached", timeout: 15_000 });
      await button("Voice setup").click();
      await page.getByText("2.2 of 5.0 GB").waitFor();

      // Closed: the card shows where it went, and the microphone has the ring too. It never closes under the pointer.
      // The page's clock stands still meanwhile: on a busy computer the pointer can take longer than the card's time.
      await page.clock.pauseAt(await page.evaluate(() => Date.now() + 10_000));
      await button("Close").last().click();
      await card.getByText("Setting Up Voice").waitFor();
      await inside(card, "the card");
      for (const [held, what] of [[ring, "the ring"], [card, "the card"]]) {
        await held.hover();
        await page.clock.fastForward(20_000);
        assert.equal(await card.getAttribute("data-state"), "open", `${where}: the card stays while the pointer is on ${what}`);
      }
      await page.clock.resume();
      const at = await inside(ring, "the ring");
      assert.ok(at.y < 80 && at.x > size.width / 2, `${where}: the ring is at the top right`);
      const drawn = await ring.locator(".voice-ring").boundingBox();
      for (const [side, length] of [["x", "width"], ["y", "height"]]) {
        assert.ok(Math.abs(drawn[side] + drawn[length] / 2 - at[side] - at[length] / 2) <= 0.5, `${where}: the ring is around its icon (${side})`);
      }
      await shoot("4-card");
      await page.keyboard.press("Escape");
      await card.waitFor({ state: "detached" });
      await button("Voice setup").waitFor();
      await shoot("5-ring");

      await ring.click();
      await card.getByRole("button", { name: "Pause" }).click();
      await card.getByText("Setup Paused").waitFor();
      await shoot("6-paused");
      await card.getByRole("button", { name: "Resume" }).click();
      await card.getByText("Setting Up Voice").waitFor();
      await engine({ state: "error", problem: { kind: "internet", detail: "" } });
      await card.getByText("Internet Dropped").waitFor();
      await shoot("7-internet-dropped");
      await card.getByRole("button", { name: "Try Again" }).click();
      await card.getByText("Setting Up Voice").waitFor();
      await page.keyboard.press("Escape");
      await card.waitFor({ state: "detached" });
      assert.deepEqual(await calls(), ["pause", "start", "start"]);

      // A press of the microphone opens the page again; here it says what stopped it.
      await button("Voice setup").click();
      await page.getByRole("heading", { name: "Set Up Voice" }).waitFor();
      await engine({ state: "error", problem: { kind: "space", detail: "", needed: 6.4e9, free: 3.4e9 } });
      await button("Check Again").waitFor({ timeout: 8000 });
      await inside(button("Check Again"), "Check Again");
      await shoot("8-no-space");
      await button("Check Again").click();
      await page.getByText("2.2 of 5.0 GB").waitFor();
      await button("Close").last().click();
      await page.keyboard.press("Escape");

      // Ready: the card waits, and Start Talking starts a talk in the open chat.
      await engine({ state: "ready", downloaded: RUNNING.total, seconds_left: null });
      await card.getByText("Voice Is Ready").waitFor();
      await shoot("9-ready");
      await calls();
      await card.getByRole("button", { name: "Start Talking" }).click();
      await ring.waitFor({ state: "detached" });
      await page.waitForFunction(() => window.__setup.calls.includes("talk"));
      assert.deepEqual(view.pageErrors, []);
      console.log(`voice setup 2976 at ${where}: ok`);
    } catch (error) {
      await shoot("failed").catch(() => undefined);
      throw new Error(`${where}: ${error.message}`, { cause: error });
    } finally {
      await view.context.close();
    }
  }));
} finally {
  await browser?.close();
  await server.close();
}
console.log("voice setup 2976 browser acceptance: ok");
