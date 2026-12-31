// Run from packages/kollabor-webui/frontend: node tests/acceptance/voice-settings-3638.browser.mjs <output folder>
// Settings > Voice (#3638): the whole app with a pretend engine and pretend microphones at 1280, 820 and 390 px. Every
// setting is saved when it is changed, a voice and a way of talking are heard, a model comes with its progress, and a
// voiceprint is recorded with the page's own microphone. Set VOICE_THEME=light for light pictures.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, streamSnapshot } from "../learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-voice-settings-3638"));
fs.mkdirSync(outputDir, { recursive: true });
const theme = process.env.VOICE_THEME ?? "dark";
const SESSION = {
  session_id: "issue-3638-voice", name: "Sapphire", agent: "coder", identity: "sapphire", profile: "default",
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
const here = (total) => ({ state: "ready", problem: null, downloaded: total, total, use: false });
const away = (total) => ({ state: "needed", problem: null, downloaded: 0, total, use: false });
const SETUP = {
  state: "ready", problem: null, downloaded: 5.03e9, total: 5.03e9, seconds_left: null, computer: "devbox", here: true, voice: "Carter", parts: {},
};
const COMPUTERS = {
  choice: "", now: "a", automatic: "a", computers: [
    { id: "a", name: "devbox", here: true, system: "Darwin", apple_chip: true, state: "ready", downloaded: 5.03e9, total: 5.03e9 },
    { id: "b", name: "studio", here: false, system: "Darwin", apple_chip: true, state: "needed", downloaded: 0, total: 5.03e9 },
    { id: "c", name: "server-1", here: false, system: "Linux", apple_chip: false, state: "unsupported", downloaded: 0, total: 0 },
  ],
};
const SETTINGS = {
  computer: "devbox", system: "Darwin", here: true, picked: false, away: null,
  preferences: {
    stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: {
    vibevoice: ["Carter", "Davis", "Emma", "Frank", "Grace", "Mike", "Samuel"],
    kokoro: ("af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky am_adam am_echo am_eric " +
      "am_fenrir am_liam am_michael am_onyx am_puck am_santa bf_alice bf_emma bf_isabella bf_lily bm_daniel bm_fable bm_george bm_lewis").split(" "),
  },
  own_voice: null,
  instructions: "Keep it short, one or two sentences.\nSay what you did, not how you did it.",
  personality: "casual",
  reasoning: "chat",
  voiceprint: false,
  answers: { with: "Quick Talk", job: "voice", remote: true, host: "chatgpt.com" },
  models: { parakeet: here(2.51e9), whisper: away(148e6), vibevoice: here(2.04e9), kokoro: away(142e6), match: away(26e6) },
};

/** In the page: the engine's voice routes and two microphones, in the test's hands. */
function pretend({ snapshot, setup, settings, computers }) {
  Object.defineProperty(navigator, "platform", { get: () => "MacIntel" });
  const voice = { now: settings, calls: [], sound: 0, reading: null, phase: "preparing" };
  window.__voice = voice;
  const mic = (deviceId, label, groupId) => ({ kind: "audioinput", deviceId, label, groupId });
  const own = [mic("default", "Default - MacBook Pro Microphone (Built-in)", "a"), mic("mac", "MacBook Pro Microphone (Built-in)", "a")];
  const pods = mic("pods", "AirPods Pro (Bluetooth)", "b");
  voice.plugged = [...own, pods];
  voice.allowed = false;
  const media = navigator.mediaDevices;
  media.enumerateDevices = async () => voice.plugged.map((it) => (voice.allowed ? it : { ...it, label: "", deviceId: "" }));
  voice.unplug = () => { voice.plugged = own; media.dispatchEvent(new Event("devicechange")); };
  voice.plug = () => { voice.plugged = [...own, pods]; media.dispatchEvent(new Event("devicechange")); };
  media.getUserMedia = async ({ audio }) => {
    voice.calls.push(`listens ${audio.deviceId?.ideal ?? "own"}`);
    if (voice.blocked) throw new DOMException("no", "NotAllowedError");
    voice.allowed = true;
    const ctx = new AudioContext();
    const out = ctx.createMediaStreamDestination();
    const tone = ctx.createOscillator();
    tone.connect(out);
    tone.start();
    return out.stream;
  };
  // The page ends a microphone test after ten seconds. Not here: on a busy computer the press on Stop comes later than that,
  // and then it starts the next test.
  const later = window.setTimeout.bind(window);
  window.setTimeout = (run, ms, ...rest) => (ms === 10_000 ? 0 : later(run, ms, ...rest));
  // The web UI's page policy (server.py): scripts come from its own files. The pretend server has no policy.
  const addModule = AudioWorklet.prototype.addModule;
  AudioWorklet.prototype.addModule = function (url, options) {
    if (new URL(url, location.href).origin !== location.origin || url.startsWith("blob:")) throw new Error(`The page's policy refuses ${url}`);
    return addModule.call(this, url, options);
  };
  const network = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const { pathname, searchParams } = new URL(input instanceof Request ? input.url : String(input), location.href);
    const method = init?.method ?? "GET";
    const [, route] = /\/voice\/((?:settings|models|own-voice|voiceprint|setup)(?:\/.*)?)$/.exec(pathname) ?? [];
    if (route?.startsWith("setup")) return Response.json(setup);
    if (pathname.endsWith("/voice/computers")) return Response.json(computers);
    if (route === "voiceprint/sound") {
      voice.sound += init.body.size;
      return Response.json(voice.phase === "done" ? { state: "done", detail: "" }
        : { state: voice.phase, detail: "", seconds: voice.phase === "reading" ? 12 : 0, target: 30 });
    }
    if (route) {
      if (method !== "GET") voice.calls.push(`${method} ${route}${searchParams.get("name") ?? ""}${typeof init.body === "string" ? ` ${init.body}` : ""}`);
      if (method === "PUT") {
        const { instructions, personality, reasoning, ...speech } = JSON.parse(init.body);
        const talk = Object.fromEntries(Object.entries({ instructions, personality, reasoning }).filter(([, value]) => value !== undefined));
        voice.now = { ...voice.now, ...talk, ...(speech.vibevoice_voice && { own_voice: null }), preferences: { ...voice.now.preferences, ...speech } };
      }
      const [, model] = route.split("/");
      if (route.startsWith("models/")) {
        const { use } = JSON.parse(init.body);
        const has = voice.now.models[model];
        const kind = model === "kokoro" || model === "vibevoice" ? "tts_engine" : "stt_engine";
        if (has.state === "ready") voice.now = { ...voice.now, preferences: { ...voice.now.preferences, ...(use && { [kind]: model }) } };
        else voice.now = { ...voice.now, models: { ...voice.now.models, [model]: { ...has, state: "running", downloaded: 0.62 * has.total, use } } };
      }
      if (route === "own-voice") voice.now = { ...voice.now, own_voice: method === "POST" ? searchParams.get("name").replace(/\.pt$/, "") : null };
      if (route === "voiceprint" && method === "POST") return Response.json({ state: "preparing", detail: "", seconds: 0, target: 30 });
      if (route === "voiceprint/reading") return Response.json({ ok: true });
      if (route === "voiceprint") voice.now = { ...voice.now, voiceprint: false };
      return Response.json(voice.now);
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
    await view.context.addInitScript(pretend, { snapshot: streamSnapshot(SESSION.session_id, HISTORY), setup: SETUP, settings: SETTINGS, computers: COMPUTERS });
    const button = (name, within = page) => within.getByRole("button", { name, exact: true });
    const setting = (name) => page.getByRole("region", { name, exact: true });
    /** What the page asked of the engine since the last look: these, in this order, and nothing else. */
    const asked = async (...expected) => {
      await page.waitForFunction((count) => window.__voice.calls.length >= count, expected.length)
        .catch(() => undefined); // the comparison says what is missing
      assert.deepEqual(await page.evaluate(() => window.__voice.calls.splice(0)), expected, where);
    };
    const engine = (now) => page.evaluate((next) => { window.__voice.now = { ...window.__voice.now, ...next }; }, now);
    const still = () => page.evaluate(() => Promise.all(document.getAnimations()
      .filter((one) => one.effect?.getComputedTiming().endTime !== Infinity).map((one) => one.finished.catch(() => null))));
    const shoot = async (name, thing) => {
      await still();
      await thing?.scrollIntoViewIfNeeded();
      const at = await page.evaluate(() => [document.documentElement, ...document.querySelectorAll("[role=dialog] .overflow-y-auto")]
        .map((one) => one.scrollWidth - one.clientWidth));
      assert.ok(at.every((over) => over <= 0), `${where}, ${name}: nothing scrolls sideways (${at})`);
      await page.screenshot({ path: path.join(outputDir, `${name}-${size.width}${theme === "light" ? "-light" : ""}.png`) });
    };
    const pressed = (name, within) => button(name, within).getAttribute("aria-pressed");

    try {
      await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await page.getByText("adds the tax").waitFor();
      const settings = page.locator('[data-sidebar="footer-actions"] button[aria-label="Settings"]').filter({ visible: true });
      if (size.width < 1024) await page.locator('[data-sidebar="trigger"]').filter({ visible: true }).first().click();
      await settings.click();
      const areas = page.getByRole("navigation", { name: "Settings areas" });
      await areas.getByRole("button", { name: "Voice", exact: true }).click();
      await button("Run Setup Again").waitFor();
      assert.equal(await pressed("Carter"), "true");
      await page.getByText("with Quick Talk, your pick in the Voice column").waitFor();
      await page.getByText("Your voice stays on this computer. Only the words go to chatgpt.com.").waitFor();
      await shoot("1-voice");
      if (size.touch) for (const name of ["Carter", "More for Agent Voice"]) assert.ok((await button(name).boundingBox()).height >= 44, `${where}: ${name} is big enough for a finger`);

      // A name is heard and picked with one press.
      await button("Emma").click();
      assert.equal(await pressed("Emma"), "true");
      await asked('PUT settings {"vibevoice_voice":"Emma"}');

      // More for the voice: a number is saved when the person leaves it, and only one that fits.
      await button("More for Agent Voice").click();
      const steps = page.getByLabel("Steps");
      await steps.fill("90");
      await steps.press("Enter");
      assert.equal(await steps.getAttribute("aria-invalid"), "true");
      await steps.fill("8");
      await steps.blur();
      await asked('PUT settings {"vibevoice_steps":8}');
      await shoot("2-more-voice", steps);

      // Kokoro is not here: it is offered, it comes with its progress, and then it speaks.
      const voice = setting("Agent Voice");
      await button("Kokoro", voice).click();
      await page.getByText("Kokoro Is Not Downloaded").waitFor();
      await shoot("3-kokoro-offer", page.getByText("Kokoro Is Not Downloaded"));
      await button("Download Kokoro").click();
      await page.getByText("Downloading Kokoro").waitFor();
      await page.getByRole("progressbar", { name: "Download Kokoro" }).waitFor();
      await page.getByText("62%").waitFor();
      await asked('POST models/kokoro {"use":true}');
      await engine({ models: { ...SETTINGS.models, kokoro: here(142e6) }, preferences: { ...SETTINGS.preferences, tts_engine: "kokoro" } });
      await button("Heart").waitFor();
      assert.equal(await pressed("Heart"), "true");
      await page.getByLabel("Speed").waitFor();
      await shoot("4-kokoro", button("Heart"));
      await button("Nova").click();
      // Its own clip, and it really plays.
      await page.waitForFunction(() => { const { src, currentTime } = document.querySelector("audio"); return src.includes("af_nova-casual") && currentTime > 0; });
      await button("VibeVoice", voice).click();
      await button("Carter").waitFor();
      await asked('PUT settings {"kokoro_voice":"af_nova"}', 'POST models/vibevoice {"use":true}');

      // A voice of one's own takes the place of the seven, until it is removed.
      await page.getByLabel("Your Own Voice").setInputFiles({ name: "studio.pt", mimeType: "application/octet-stream", buffer: Buffer.from("voice") });
      await voice.getByText("studio", { exact: true }).waitFor();
      assert.equal(await pressed("Carter"), "false");
      await button("Remove").click();
      await button("Choose File").waitFor();
      await asked("POST own-voicestudio.pt", "DELETE own-voice");
      await button("More for Agent Voice").click();

      // The microphone: a browser says the names after the first Test. The pick is this device's own.
      const microphone = setting("Microphone");
      await microphone.getByText("The one your Mac uses").waitFor();
      await button("More for Microphone").click();
      await button("Test").click();
      await page.getByText("Say something.").waitFor();
      await microphone.getByText("MacBook Pro Microphone right now").waitFor();
      await page.waitForFunction(() => Number(document.querySelector("[style*='--voice-level']")?.style.getPropertyValue("--voice-level")) > 0.5);
      await shoot("5-microphone", button("Stop"));
      await button("Stop").click();
      await button("AirPods Pro").click();
      await microphone.getByText("only on this computer").waitFor();
      await button("Test").click();
      await button("Stop").click();
      await asked("listens own", "listens pods");
      await page.evaluate(() => window.__voice.unplug());
      await microphone.getByText("AirPods Pro is not connected").waitFor();
      await shoot("6-microphone-away", microphone.getByText("AirPods Pro is not connected"));
      await page.evaluate(() => window.__voice.plug());
      await microphone.getByText("only on this computer").waitFor();
      await page.evaluate(() => { window.__voice.blocked = true; });
      await button("Test").click();
      await page.getByText("The microphone is blocked.").waitFor();
      await shoot("7-microphone-blocked", button("Allow Microphone"));
      await page.evaluate(() => { window.__voice.blocked = false; });
      await page.getByRole("button", { name: /^Same as This Mac/ }).click();
      await button("More for Microphone").click();
      await asked("listens pods");

      // How it talks, and what the agent is told.
      await button("Professional").click();
      await page.getByText("“The cart total has been corrected, and every test has passed.”").waitFor();
      await button("More for How It Talks").click();
      await button("Low").click();
      const told = page.getByLabel("Instructions");
      await told.fill("Talk like a pilot.");
      await told.blur();
      await asked('PUT settings {"personality":"professional"}', 'PUT settings {"reasoning":"low"}', 'PUT settings {"instructions":"Talk like a pilot."}');
      await shoot("8-more-talks", told);
      await button("More for How It Talks").click();

      // Only My Voice: the page records with its own microphone, half a second at a time.
      const onlyMe = page.getByRole("switch", { name: "Only My Voice" });
      await onlyMe.click();
      await button("Record Your Voice").click();
      await page.getByText("Getting Ready").waitFor();
      await page.evaluate(() => { window.__voice.phase = "reading"; });
      await page.getByText("Read This Out Loud").waitFor();
      await page.getByText("12 of 30 seconds").waitFor();
      await shoot("9-reading", button("Cancel"));
      await page.waitForFunction(() => window.__voice.sound > 32_000); // more than a second of 16-bit sound at 16000 a second
      await button("Cancel").click();
      await button("Record Your Voice").waitFor();
      await asked('PUT settings {"speaker_gate":true}', "listens own", "POST voiceprint", "DELETE voiceprint/reading");
      await button("Record Your Voice").click();
      await page.getByText("Read This Out Loud").waitFor();
      await engine({ voiceprint: true });
      await page.evaluate(() => { window.__voice.phase = "done"; });
      await page.getByText("Kollab knows your voice. It did not keep the recording.").waitFor();
      await button("More for Only My Voice").click();
      const sure = page.getByLabel("How Sure It Must Be");
      assert.equal(await sure.inputValue(), "35");
      await sure.fill("45");
      await sure.press("Enter");
      await asked("listens own", "POST voiceprint", 'PUT settings {"speaker_threshold":0.45}');
      await shoot("10-only-my-voice", sure);

      // Which computer it is, and its models, on a page of their own.
      await setting("Runs On").getByText("this Mac, picked by Kollab").waitFor();
      await button("Change").click();
      await page.getByText("Takes the best one that is on. Right now that is devbox").waitFor();
      await page.getByRole("heading", { name: "Models on devbox" }).waitFor();
      const model = (name) => page.locator(`[data-model=${name}]`);
      await model("parakeet").getByText("In Use").waitFor();
      await button("Download Whisper Base").click();
      await model("whisper").getByText("62%").waitFor();
      await shoot("11-runs-on");
      await engine({ models: { ...SETTINGS.models, whisper: { ...away(148e6), state: "error", downloaded: 92e6, problem: { kind: "internet", detail: "" } } } });
      await model("whisper").getByText("Internet Dropped. 92 of 148 MB is kept").waitFor();
      await shoot("12-model-stopped");
      await button("Back to Voice").click();
      await button("Change in Providers").click();
      await page.getByRole("heading", { name: "Providers", exact: true }).first().waitFor();
      assert.deepEqual(view.pageErrors, []);
      console.log(`voice settings 3638 at ${where}: ok`);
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
console.log("voice settings 3638 browser acceptance: ok");
