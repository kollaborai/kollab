// Run from packages/kollabor-webui/frontend: node tests/acceptance/voice-microphone-3627.browser.mjs <output folder>
// The microphone in the message box shows what voice is doing (#3627): the whole app with a pretend engine and voice
// room, through every state at 1280, 820 and 390 px. The microphone never moves, the message box keeps its height,
// nothing but icons shows, and a problem is one line with one button. Set VOICE_THEME=light for light pictures.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, streamSnapshot } from "../learn-browser-acceptance.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-voice-microphone-3627"));
fs.mkdirSync(outputDir, { recursive: true });
const theme = process.env.VOICE_THEME ?? "dark";
const SESSION = {
  session_id: "issue-3627-voice", name: "Sapphire", agent: "coder", identity: "sapphire", profile: "default",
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

/** In the page: the engine's voice routes, the chat's stream and the voice room, all in the test's hands. */
function pretend({ snapshot, terminal }) {
  const text = new TextEncoder();
  const send = (stream, event) => stream.enqueue(text.encode(`data: ${JSON.stringify(event)}\n\n`));
  let seq = 0;
  let chatSeq = snapshot.seq;
  const voice = {
    level: 0, refuse: "", ready: true, starts: 0,
    say: (state, extra = {}) => voice.event("voice.state", { state, ...extra }),
    event: (event, payload) => send(voice.events, {
      schema_version: 1, event_id: String(++seq), event, voice_session_id: "v1", turn_id: null, generation: 1,
      sequence: seq, occurred_at_utc_ms: Date.now(), payload,
    }),
    chat: (type, data) => send(voice.chatStream, { ...snapshot, seq: ++chatSeq, type, data }),
  };
  window.__voice = voice;
  const view = {
    voice_session_id: "v1", control_session_id: "s", conversation_session_id: "s", agent_id: "sapphire", thread_id: null,
    voice_provider_profile_id: "p", voice_prompt_revision: "r", generation: 1, detail: null, retryable: false,
    remote_llm: true, remote_llm_host: "chatgpt.com",
  };
  const stream = (open) => new Response(new ReadableStream({ start: open }), { headers: { "Content-Type": "text/event-stream" } });
  const network = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), location.href);
    const method = init?.method ?? "GET";
    if (/\/sessions\/[^/]+\/voice$/.test(url.pathname) && method === "POST") {
      voice.starts += 1;
      voice.events = null; // the last talk's stream does not take the next one's words
      return Response.json({ ...view, state: voice.ready ? "ready" : "starting" });
    }
    if (url.pathname.endsWith("/voice/sessions/v1/events")) return stream((controller) => { voice.events = controller; });
    if (url.pathname.endsWith("/voice/sessions/v1/join")) {
      return Response.json({ voice_session_id: "v1", generation: 1, room_name: "r", livekit_url: "ws://127.0.0.1:1", participant_token: "t", expires_at_utc_ms: 0 });
    }
    if (url.pathname.endsWith("/voice/sessions/v1")) return Response.json({ ...view, state: "stopped" });
    if (terminal && /\/sessions\/[^/]+\/state$/.test(url.pathname)) {
      return Response.json({ system: { voice_requested: true, voice_activity: { stage: "listening", level: 0 } } });
    }
    // The microphone only shows where the agent has /voice.
    if (/\/sessions\/[^/]+\/commands$/.test(url.pathname)) {
      return Response.json({ commands: [{ name: "voice", description: "Talk to the agent.", enabled: true }] });
    }
    if (/\/sessions\/[^/]+\/stream$/.test(url.pathname)) {
      return stream((controller) => { voice.chatStream = controller; if (!url.searchParams.has("after")) send(controller, snapshot); });
    }
    return network(input, init);
  };
}

/** Where the buttons, the input and the message box are now. */
const measure = () => {
  const box = (node) => {
    const { left, right, top, bottom, width, height } = node.getBoundingClientRect();
    return { left, right, top, bottom, width, height };
  };
  const row = document.querySelector(".aui-composer-row");
  const shell = document.querySelector('[data-slot="aui_composer-shell"]');
  const seen = (node) => [...node.childNodes].filter((child) => !child.classList?.contains("sr-only")).map((child) => child.textContent).join("").trim();
  const buttons = [...document.querySelector(".aui-composer-slot").querySelectorAll("button")]
    .map((node) => ({ name: node.getAttribute("aria-label"), text: seen(node), ...box(node) }));
  return { shell: box(shell), row: box(row), input: box(row.querySelector("textarea")), buttons, page: document.documentElement.scrollWidth, width: innerWidth };
};
const names = (at) => at.buttons.map((button) => button.name);
const near = (a, b, what) => assert.ok(Math.abs(a - b) <= 0.5, `${what}: ${a} and ${b}`);

const { server, baseUrl } = await openVite({
  plugins: [{
    name: "pretend-voice-room", enforce: "pre",
    resolveId: (source, importer) => source === "./livekit-room" && importer?.split("?")[0].endsWith("/src/voice/voice-room.tsx")
      ? path.join(here, "voice-microphone-3627.room.ts") : null,
  }],
});
let browser;
try {
  browser = await launchAcceptanceBrowser();
  await Promise.all(SIZES.map(async (size) => {
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), {
      viewport: { width: size.width, height: size.height }, isMobile: size.touch, reducedMotion: "reduce",
    });
    const { page } = view;
    const where = `${size.width} px`;
    await view.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY) });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const say = async (state, extra) => {
      await page.waitForFunction(() => window.__voice.events); // a new talk opens its stream after the button changed
      await page.evaluate(([s, e]) => window.__voice.say(s, e), [state, extra]);
    };
    const set = (values) => page.evaluate((v) => Object.assign(window.__voice, v), values);
    const chat = (type, data) => page.evaluate(([t, d]) => window.__voice.chat(t, d), [type, data]);
    const shoot = (name) => page.screenshot({ path: path.join(outputDir, `${name}-${size.width}${theme === "light" ? "-light" : ""}.png`) });
    const spoken = (words) => page.waitForFunction(
      (line) => [...document.querySelectorAll('.aui-composer-slot [role="status"]')].some((node) => node.textContent === line), words);

    let off;
    /** Every state: same microphone, same height, nothing outside the box, nothing to read. */
    const check = async (state, shown, picture) => {
      const at = await page.evaluate(measure);
      assert.deepEqual(names(at), shown, `${where}, ${state}: the buttons`);
      assert.equal(at.page, at.width, `${where}, ${state}: the page does not scroll sideways`);
      for (const [index, one] of at.buttons.entries()) {
        assert.equal(one.text, "", `${where}, ${state}: "${one.name}" is an icon`);
        assert.ok(one.left >= at.row.left - 0.5 && one.right <= at.row.right + 0.5, `${where}, ${state}: "${one.name}" stays in the message box`);
        if (index) assert.ok(one.left >= at.buttons[index - 1].right, `${where}, ${state}: "${one.name}" covers its neighbor`);
        if (size.touch) assert.ok(one.width >= 44 && one.height >= 44, `${where}, ${state}: "${one.name}" is big enough for a finger`);
      }
      if (off && shown.length && !["Send message", "Send message while generating"].includes(shown.at(-1))) {
        const [mic, before] = [at.buttons.at(-1), off.buttons.at(-1)];
        for (const side of ["left", "right", "width"]) near(mic[side], before[side], `${where}, ${state}: the microphone moved (${side})`);
      }
      if (picture) await shoot(picture);
      return at;
    };

    try {
      await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await button("Talk").waitFor();
      await page.getByText("adds the tax").waitFor();
      off = await check("off", ["Talk"], "1-off");
      const still = (at, state) => near(at.shell.height, off.shell.height, `${where}, ${state}: the message box changed its height`);

      await set({ ready: false });
      await button("Talk").click();
      await button("Voice is starting").waitFor();
      await page.mouse.move(5, 5);
      still(await check("starting", ["Turn voice off", "Voice is starting"], "2-starting"), "starting");
      await say("downloading_models", { download: { model: "parakeet", bytes_done: 900e6, bytes_total: 2.5e9 } });
      await page.waitForFunction(() => !document.querySelector(".voice-ring[data-spins]"));
      await check("setting up", ["Turn voice off", "Voice is starting"], "3-setting-up");
      await page.getByText("Setting up voice: 900 MB of 2.5 GB.").waitFor(); // a long start says what it does
      await shoot("4-setting-up-long");

      await say("ready");
      await button("Mute").waitFor();
      await say("listening");
      still(await check("listening", ["Turn voice off", "Mute"], "5-listening"), "listening");
      await spoken("Kollab hears you.");
      await set({ level: 0.7 });
      await say("hearing");
      await page.waitForFunction(() => document.querySelector(".voice-glow")?.dataset.talking === "true");
      still(await check("you talk", ["Turn voice off", "Mute"], "6-you-talk"), "you talk");

      await chat("turn.state", { turn_id: "t1", state: "running", input_ids: [] });
      await say("thinking");
      await button("Stop generating").waitFor();
      still(await check("the agent thinks", ["Stop generating", "Turn voice off", "Mute"], "7-agent-thinks"), "the agent thinks");
      await chat("turn.state", { turn_id: "t1", state: "ended", input_ids: [] });
      await say("speaking");
      await button("Stop generating").waitFor({ state: "detached" });
      still(await check("the agent talks", ["Turn voice off", "Mute"], "8-agent-talks"), "the agent talks");

      await button("Mute").click();
      await button("Unmute").waitFor();
      await spoken("The microphone is muted.");
      await page.mouse.move(5, 5);
      still(await check("muted", ["Turn voice off", "Unmute"], "9-muted"), "muted");
      await button("Unmute").click();
      await button("Mute").waitFor();

      const input = page.getByRole("textbox", { name: "Message input" });
      await input.fill("One more thing, it also has to work with two coupons");
      const typing = await check("you type while voice is on", ["Send message", "Turn voice off", "Mute"], "10-you-type");
      assert.ok(typing.input.width >= 160, `${where}: ${typing.input.width} px are left to type in`);
      await input.fill("");

      await button("Turn voice off").click();
      await button("Talk").waitFor();
      await spoken("Voice is off.");
      still(await check("off again", ["Talk"]), "off again");
      await input.fill("Typing as always");
      await check("you type", ["Send message"], "11-typing-voice-off");
      await input.fill("");

      // What goes wrong is one line and one button above the message, and it goes when the person types on.
      const notice = page.locator('[data-slot="aui_voice-notice"]');
      const breaks = async (name, line, action, how) => {
        await how();
        await notice.getByText(line, { exact: true }).waitFor();
        if (action) assert.equal(await notice.getByRole("button").innerText(), action, `${where}: the button for "${line}"`);
        await check(name, ["Talk"], name);
        await input.fill("x");
        await notice.waitFor({ state: "detached" });
        await input.fill("");
      };
      const fails = (detail, state = "error") => async () => {
        await set({ ready: false });
        await button("Talk").click();
        await button("Voice is starting").waitFor();
        await say(state, { detail, retryable: true });
      };
      await breaks("12-stopped", "Voice stopped.", "Start Again", fails("Voice worker exited before joining."));
      await breaks("13-another-chat", "Voice is on in another chat.", "Use It Here", fails("Voice is active in another chat"));
      await breaks("14-cannot-run", "Voice cannot run on this computer.", null, fails("Voice needs an Apple silicon Mac to hear you."));
      await breaks("15-blocked", "The microphone is blocked.", "Allow Microphone", async () => {
        await set({ ready: true, refuse: "NotAllowedError" });
        await button("Talk").click();
      });

      // Asked again and still no: the line says where to change it. Then it works.
      await button("Talk").click();
      await notice.getByRole("button", { name: "Allow Microphone" }).click();
      await notice.getByText("Press the icon next to the address, then switch the microphone on.").waitFor();
      await shoot("20-still-blocked");
      await set({ refuse: "" });
      await notice.getByRole("button", { name: "Try Again" }).click();
      await button("Mute").waitFor();
      await button("Turn voice off").click();

      // Start Again starts, and works.
      const starts = await page.evaluate(() => window.__voice.starts);
      await fails("Voice worker exited before joining.")();
      await set({ ready: true, refuse: "" });
      await notice.getByRole("button", { name: "Start Again" }).click();
      await button("Mute").waitFor();
      assert.equal(await notice.count(), 0, `${where}: the line is gone once voice is back`);
      assert.equal(await page.evaluate(() => window.__voice.starts), starts + 2);

      // Reduced motion: nothing moves by itself.
      const moves = await page.evaluate(() => [...document.querySelectorAll(".aui-composer-slot *")]
        .filter((node) => getComputedStyle(node).animationName !== "none").length);
      assert.equal(moves, 0, `${where}: nothing in the message box moves by itself with reduced motion`);
      assert.deepEqual(view.pageErrors, []);
      assert.deepEqual(view.consoleErrors, []);
      console.log(`voice microphone 3627 at ${where}: ok`);
    } catch (error) {
      await shoot("failed").catch(() => undefined);
      throw new Error(`${where}: ${error.message}`, { cause: error });
    } finally {
      await view.context.close();
    }
  }));

  if (theme === "dark") {
    // The hover card says what a press does, and where the voice goes once the engine said so.
    const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), { viewport: { width: 1280, height: 800 } });
    await view.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY) });
    const { page } = view;
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await page.evaluate(() => document.documentElement.classList.add("dark"));
    const button = (name) => page.getByRole("button", { name, exact: true });
    const card = async (name, words, picture) => {
      await page.mouse.move(5, 5);
      await button(name).hover();
      await page.getByText(words, { exact: true }).waitFor();
      await page.screenshot({ path: path.join(outputDir, `${picture}-1280.png`) });
    };
    await card("Talk", "Talk instead of typing. The first time, Kollab sets voice up for you.", "16-card-talk");
    await button("Talk").click();
    await card("Mute", "Kollab hears you now.", "17-card-mute");
    await card("Turn voice off", "You can keep typing.", "18-card-off");
    await button("Turn voice off").click();
    await card("Talk", "Talk instead of typing. Your voice stays on this computer. Only the words go to chatgpt.com.", "19-card-talk-ready");
    await view.context.close();

    // /voice was typed in the chat or the terminal: the computer listens, so the microphone is green and ends that.
    const typed = await openPage(browser, baseUrl, makeFixtures({ sessions: [SESSION], history: HISTORY }), { viewport: { width: 1280, height: 800 } });
    await typed.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY), terminal: true });
    await typed.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await typed.page.getByRole("button", { name: "Turn voice off", exact: true }).waitFor();
    assert.deepEqual(names(await typed.page.evaluate(measure)), ["Turn voice off"], "/voice is on: one green microphone");
    assert.equal(await typed.page.locator(".voice-glow").count(), 1);
    await typed.context.close();
  }
} finally {
  await browser?.close();
  await server.close();
}
console.log("voice microphone 3627 browser acceptance: ok");
