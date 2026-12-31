// Run from packages/kollabor-webui/frontend: node tests/acceptance/voice-runs-on-904.browser.mjs <output folder>
// Settings > Voice > Runs On (#904): the whole app with a pretend engine at 1280, 820 and 390 px. The page is open on a
// Linux computer that cannot hear or speak. A press on the microphone leads to the list, one of the person's Macs is
// downloaded to and used, and one that is switched off says so. Then a server hears and speaks, and an online service
// (#3685). Set VOICE_THEME=light for light pictures.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, streamSnapshot } from "../learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-voice-runs-on-904"));
fs.mkdirSync(outputDir, { recursive: true });
const theme = process.env.VOICE_THEME ?? "dark";
const SESSION = {
  session_id: "issue-904-voice", name: "Sapphire", agent: "coder", identity: "sapphire", profile: "default",
  workspace: "/shop", external: false,
};
const HISTORY = [
  { role: "user", content: "Take a look at the cart total." },
  { role: "assistant", content: "Done. It adds up the items, takes off one discount and adds the tax." },
];
const SIZES = [
  { width: 1280, height: 800, touch: false },
  { width: 1440, height: 900, touch: false },
  { width: 820, height: 1100, touch: false },
  { width: 390, height: 844, touch: true },
];
const GB = 1e9;
const model = (total, here) => ({ state: here ? "ready" : "needed", problem: null, downloaded: here ? total : 0, total, use: false });
const mac = { here: false, system: "Darwin", apple_chip: true, total: 5.03 * GB };
const COMPUTERS = [
  { id: "linux", name: "server-1", here: true, system: "Linux", apple_chip: false, state: "unsupported", downloaded: 0, total: 0 },
  { ...mac, id: "devbox", name: "devbox", state: "ready", downloaded: 5.03 * GB },
  { ...mac, id: "studio", name: "studio", state: "needed", downloaded: 0 },
  { id: "attic", name: "attic", here: false, system: "Darwin", apple_chip: true, state: "off" },
];
const SETTINGS = {
  computer: "server-1", system: "Linux", here: true, picked: false, away: null,
  preferences: {
    stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: { vibevoice: ["Carter", "Davis", "Emma", "Frank", "Grace", "Mike", "Samuel"], kokoro: ["af_heart"] },
  own_voice: null, instructions: "Keep it short, one or two sentences.", personality: "casual", reasoning: "chat", voiceprint: false,
  answers: { with: null, job: "default", remote: true, host: "chatgpt.com" },
  models: { parakeet: model(2.51e9), whisper: model(148e6), vibevoice: model(2.04e9), kokoro: model(142e6), match: model(26e6) },
};

const SERVER = "voice.example.com";

/** In the page: an engine whose computers the test switches on and off. */
function pretend({ snapshot, computers, settings }) {
  const GB = 1e9;
  Object.defineProperty(navigator, "platform", { get: () => "Linux x86_64" });
  const voice = { calls: [], computers, choice: "", on: false, room: 0, settings, servers: { server: null, online: null } };
  window.__voice = voice;
  voice.set = (id, change) => { voice.computers = voice.computers.map((it) => (it.id === id ? { ...it, ...change } : it)); };
  const works = (it) => !!it && !["unsupported", "off"].includes(it.state);
  const served = () => voice.servers[voice.choice];
  const automatic = () => (voice.on ? voice.computers.find((it) => it.state === "ready") ?? voice.computers.find(works) : null);
  const used = () => voice.computers.find((it) => it.id === voice.choice) ?? automatic();
  const list = () => ({
    choice: voice.choice, now: served() ? voice.choice : works(used()) ? used().id : "", automatic: automatic()?.id ?? "",
    computers: voice.on ? voice.computers : voice.computers.slice(0, 1), servers: voice.servers,
  });
  const setup = () => {
    if (served()) {
      return { state: voice.room ? "ready" : "needed", problem: null, downloaded: voice.room, total: 0.15 * GB, seconds_left: null, parts: {}, computer: served().host, here: false, voice: null, server: served() };
    }
    const it = used();
    if (!it) return { state: "unsupported", problem: null, downloaded: 0, total: 0, seconds_left: null, parts: {}, computer: "server-1", here: true, voice: "Carter" };
    if (it.state === "off") {
      return { state: "away", problem: { kind: "off", detail: `${it.name} is off. Voice runs there.` }, downloaded: 0, total: 0, seconds_left: null, parts: {}, computer: it.name, here: false, voice: null };
    }
    const [downloaded, total] = [it.downloaded + voice.room, it.total + 0.15 * GB];
    const state = it.state !== "ready" ? it.state : voice.room ? "ready" : "needed";
    return { state, problem: null, downloaded, total, seconds_left: 230, parts: {}, computer: it.name, here: false, voice: "Carter" };
  };
  const about = () => {
    if (served()) {
      const { preferences, voices, models, own_voice, voiceprint, ...talk } = voice.settings;
      return { ...talk, computer: served().host, system: "", here: false, picked: true, server: served() };
    }
    const it = used();
    if (!it) return voice.settings;
    if (it.state === "off") return { ...voice.settings, computer: it.name, here: false, picked: !!voice.choice, away: `${it.name} is off.`, preferences: undefined, models: undefined };
    const here = it.state === "ready";
    const models = Object.fromEntries(Object.entries(voice.settings.models).map(([name, one]) =>
      [name, here && name !== "kokoro" && name !== "whisper" ? { ...one, state: "ready", downloaded: one.total } : one]));
    return { ...voice.settings, computer: it.name, system: it.system, here: false, picked: !!voice.choice, models };
  };
  const refuse = (detail, status) => Response.json({ detail }, { status });
  const network = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const { pathname } = new URL(input instanceof Request ? input.url : String(input), location.href);
    const method = init?.method ?? "GET";
    const [, route] = /\/voice\/((?:settings|setup|computers|servers)(?:\/.*)?)$/.exec(pathname) ?? [];
    if (route && method !== "GET") voice.calls.push(`${method} ${route}${init.body ? ` ${init.body}` : ""}`);
    if (route?.startsWith("servers/")) {
      const kind = route.slice(8);
      if (method === "DELETE") {
        voice.servers[kind] = null;
        voice.choice = "";
        return Response.json(list());
      }
      const { key, secret, ...fields } = JSON.parse(init.body);
      const { host } = new URL(fields.address);
      if (key === "wrong") return refuse(`${host} does not accept this API key.`, 422);
      voice.servers[kind] = { ...fields, host, company: kind === "online", has_key: key !== "", has_secret: secret !== "" };
      voice.choice = kind;
      return Response.json(list());
    }
    if (route === "computers") {
      if (method === "PUT") voice.choice = JSON.parse(init.body).id;
      return Response.json(list());
    }
    if (route?.startsWith("setup")) {
      if (route === "setup/start" && used().state === "needed") voice.set(used().id, { state: "running", downloaded: 1.8 * GB });
      else if (route === "setup/start") voice.room = 0.15 * GB;
      return Response.json(setup());
    }
    if (route) return Response.json(about());
    if (/\/sessions\/[^/]+\/voice$/.test(pathname) && method === "POST") {
      voice.calls.push("talk");
      return used()?.state === "off" ? refuse(`${used().name} is off. Voice runs there.`, 503) : refuse("Voice cannot run on this computer.", 422);
    }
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
    await view.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY), computers: COMPUTERS, settings: SETTINGS });
    const button = (name, within = page) => within.getByRole("button", { name, exact: true });
    const row = (name) => page.locator(`[data-computer="${name}"]`);
    const pick = (name) => row(name).locator("button[aria-pressed]");
    const asked = async (...expected) => {
      await page.waitForFunction((count) => window.__voice.calls.length >= count, expected.length).catch(() => undefined);
      assert.deepEqual(await page.evaluate(() => window.__voice.calls.splice(0)), expected, where);
    };
    const set = (id, change) => page.evaluate(([one, next]) => window.__voice.set(one, next), [id, change]);
    /** The page looks again when the person comes back to it. */
    const look = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
    const still = () => page.evaluate(() => Promise.all(document.getAnimations()
      .filter((one) => one.effect?.getComputedTiming().endTime !== Infinity).map((one) => one.finished.catch(() => null))));
    const shoot = async (name) => {
      await still();
      const at = await page.evaluate(() => [document.documentElement, ...document.querySelectorAll("[role=dialog] .overflow-y-auto")]
        .map((one) => one.scrollWidth - one.clientWidth));
      assert.ok(at.every((over) => over <= 0), `${where}, ${name}: nothing scrolls sideways (${at})`);
      await page.screenshot({ path: path.join(outputDir, `${name}-${size.width}${theme === "light" ? "-light" : ""}.png`) });
    };
    const notice = page.locator('[data-slot="aui_voice-notice"]');
    const close = () => page.keyboard.press("Escape").then(() => page.getByRole("dialog").waitFor({ state: "detached" }));

    try {
      await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await page.getByText("adds the tax").waitFor();

      // Nothing here can hear or speak: the chat says so, and its button leads to the list.
      await button("Talk").click();
      await notice.getByText("Voice cannot run on this computer.").waitFor();
      await asked("talk");
      await shoot("1-chat-cannot-run");
      await notice.getByRole("button", { name: "Choose Where It Runs" }).click();
      await page.getByRole("heading", { name: "Runs On", exact: true }).waitFor();
      await pick("server-1").getByText("Cannot run voice").waitFor();
      await page.getByText("Voice needs a Mac with an Apple chip that is on.").waitFor();
      await shoot("2-no-computer");

      // Two Macs come on. Automatic takes the one that has voice, by itself.
      await page.evaluate(() => { window.__voice.on = true; });
      await page.getByText("Right now that is devbox").waitFor({ timeout: 15_000 });
      assert.equal(await pick("server-1").isDisabled(), true);
      assert.equal(await pick("attic").isDisabled(), true);
      await button("Download, 0.1 GB").waitFor(); // what this computer needs for the room
      await shoot("3-runs-on");
      if (size.touch) assert.ok((await pick("studio").boundingBox()).height >= 44, `${where}: a computer is big enough for a finger`);

      // Another one is picked. It needs its download first, and the row shows how far that is.
      await pick("studio").click();
      await button("Download, 5 GB").click();
      await row("studio").getByRole("progressbar").waitFor();
      await asked('PUT computers {"id":"studio"}', "POST setup/start");
      assert.equal(await pick("studio").getAttribute("aria-pressed"), "true");
      await shoot("4-downloads");

      // Behind the list the setup goes on, and says which computer it is about.
      await button("Back to Voice").click();
      await page.getByText("studio hears you and speaks. Kollab gets both computers ready, only this once.").waitFor();
      await page.getByText("Your voice goes to studio, your own computer, and stays there.").waitFor();
      if (size.width === 820) {
        const privacy = await page.getByText(/Only the words go to the agent's model/).boundingBox();
        const footer = await page.locator("footer").filter({ hasText: "Downloading" }).boundingBox();
        assert.ok(privacy && footer && privacy.y + privacy.height <= footer.y, `${where}: setup privacy explanation clears the download footer`);
      }
      await shoot("5-setup");

      // Whoever has a server need not wait for the end of it (#3685).
      await button("Choose Where It Runs").click();
      await page.getByRole("heading", { name: "Runs On", exact: true }).waitFor();
      await button("Back to Voice").click();
      await page.getByRole("heading", { name: "Set Up Voice" }).waitFor();

      // It is ready: the settings are the ones of that computer.
      await page.evaluate(() => { window.__voice.set("studio", { state: "ready", downloaded: 5.03e9 }); window.__voice.room = 0.15e9; });
      await page.getByRole("heading", { name: "Voice Is Ready" }).waitFor();
      await button("Close").click();
      await page.getByRole("dialog").waitFor({ state: "detached" });
      const settings = page.locator('[data-sidebar="footer-actions"] button[aria-label="Settings"]').filter({ visible: true });
      const openVoice = async () => {
        if (size.width < 1024) await page.locator('[data-sidebar="trigger"]').filter({ visible: true }).first().click();
        await settings.click();
        await page.getByRole("navigation", { name: "Settings areas" }).getByRole("button", { name: "Voice", exact: true }).click();
      };
      await openVoice();
      const runsOn = page.getByRole("region", { name: "Runs On", exact: true });
      await runsOn.getByText("studio", { exact: true }).waitFor();
      await page.getByText("Your voice goes to studio, your own computer, and stays there. Only the words go to chatgpt.com.").waitFor();
      await runsOn.scrollIntoViewIfNeeded();
      await shoot("6-voice");

      // Somebody switches it off. Nothing takes its place: the person picked it.
      await set("studio", { state: "off" });
      await look();
      await page.getByRole("heading", { name: "studio Is Off" }).waitFor();
      await shoot("7-off");
      await close();
      await button("Talk").click();
      await notice.getByText("studio is off. Voice runs there.").waitFor();
      await shoot("8-chat-off");
      await notice.getByRole("button", { name: "Change" }).click();
      await pick("studio").getByText("Off").waitFor();
      assert.equal(await page.getByRole("heading", { name: /^Models on/ }).count(), 0);
      await shoot("9-picked-is-off");
      await page.getByRole("button", { name: /^Automatic/ }).click();
      await page.getByRole("heading", { name: "Models on devbox" }).waitFor();
      await asked("talk", 'PUT computers {"id":""}');

      // A server of one's own (#3685): its fields, a key that is wrong, and one that is right.
      const elsewhere = page.getByRole("region", { name: "Somewhere Else", exact: true });
      const place = (name) => elsewhere.getByRole("button", { name: new RegExp(`^${name}`) });
      const own = page.getByRole("form", { name: "Your Own Server" });
      await place("Your Own Server").click();
      await own.getByText("Kollab uses it once the test passes.").waitFor();
      await own.scrollIntoViewIfNeeded();
      await shoot("10-own-server-new");
      if (size.touch) {
        for (const field of await own.getByRole("textbox").all()) assert.ok((await field.boundingBox()).height >= 44, `${where}: a field is big enough for a finger`);
      }
      await button("LiveKit", own).click();
      await own.getByLabel("Address", { exact: true }).fill(`wss://${SERVER}`);
      await own.getByLabel("API Key", { exact: true }).fill("wrong");
      await own.getByLabel("API Secret", { exact: true }).fill("s1");
      await own.getByLabel("API Secret", { exact: true }).press("Enter");
      await own.getByRole("alert").getByText(`${SERVER} does not accept this API key.`).waitFor();
      await own.scrollIntoViewIfNeeded();
      await shoot("11-own-server-wrong-key");
      await own.getByLabel("API Key", { exact: true }).fill("right");
      await own.getByLabel("Voice", { exact: true }).fill("anna");
      await button("Test", own).click();
      await own.getByText("It hears and speaks").waitFor();
      await page.getByText(`Your voice goes to ${SERVER}, your own server.`).waitFor();
      assert.equal(await page.getByRole("heading", { name: /^Models on/ }).count(), 0);
      await asked(...[["", "wrong"], ["anna", "right"]].map(([voice, key]) => `POST servers/server ${JSON.stringify({
        address: `wss://${SERVER}`, speak_address: "", hearing_model: "", speaking_model: "", voice, key, secret: "s1", way: "livekit",
      })}`));
      await own.scrollIntoViewIfNeeded();
      await shoot("12-own-server");
      // The page scrolls to the form, and nothing lies over the place it belongs to.
      await place("Your Own Server").scrollIntoViewIfNeeded();
      const over = await place("Your Own Server").getByText("Your Own Server", { exact: true }).evaluate((name) => {
        const box = name.getBoundingClientRect();
        const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
        return name.closest("button").contains(top) ? null : top?.textContent;
      });
      assert.equal(over, null, `${where}: "${over}" lies over Your Own Server`);

      // The settings are about the server now.
      await button("Back to Voice").click();
      await page.getByRole("region", { name: "Agent Voice", exact: true }).getByText("anna", { exact: true }).waitFor();
      await page.getByText(`Your voice goes to ${SERVER}, your own server. Only the words go to chatgpt.com.`).waitFor();
      await shoot("13-voice-on-a-server");

      // A company's service takes its place, and is taken away again.
      await runsOn.getByRole("button", { name: "Change" }).click();
      await place("Online Service").click();
      const online = page.getByRole("form", { name: "Online Service" });
      await online.getByLabel("API Key", { exact: true }).fill("k1");
      await online.scrollIntoViewIfNeeded();
      await shoot("14-online-service");
      await button("Test", online).click();
      await page.getByText("Your voice goes to openrouter.ai, a company's service.").waitFor();
      await button("Remove", online).click();
      await place("Online Service").getByText("Not set up").waitFor();
      await page.getByRole("heading", { name: "Models on devbox" }).waitFor();
      await page.evaluate(() => { window.__voice.calls.length = 0; });
      await close();
      assert.deepEqual(view.pageErrors, []);
      console.log(`voice runs on 904 at ${where}: ok`);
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
console.log("voice runs on 904 browser acceptance: ok");
