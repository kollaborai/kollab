// Real Chromium, real relay service, real signed app from a scratch PhoneLink host.
// Scratch ports + scratch HOME; never touches the user's engine or ~/.kollab.
//   node tests/phonelink-browser-e2e.mjs [--shots <dir>]
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { until } from "./learn-browser-acceptance.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "../../../..");
const shots = process.argv.includes("--shots") ? process.argv[process.argv.indexOf("--shots") + 1] : "";
import net from "node:net";
const freePort = () =>
  new Promise((resolve) => {
    const probe = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
const relayPort = await freePort();
const controlPort = await freePort();
const origin = "https://relay.example";
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "phonelink-e2e-"));
const packages = ["", ...["ai", "tui", "events", "config", "agent", "plugins", "engine"].map((n) => `packages/kollabor-${n}/src`), "packages/kollabor-webui/src"];
const harness = spawn(process.env.PYTHON || "python", ["tests/live/phonelink_harness.py", relayPort, controlPort, path.join(scratch, "s")], {
  cwd: repo,
  env: { ...process.env, HOME: scratch, KOLLAB_NO_KEYRING: "1", PYTHONPATH: packages.map((p) => path.join(repo, p)).join(":") },
  stdio: ["ignore", "pipe", "inherit"],
});
await new Promise((resolve, reject) => {
  harness.stdout.on("data", (chunk) => String(chunk).includes("ready") && resolve());
  harness.on("exit", () => reject(new Error("harness exited")));
});
console.error("harness ready");
const control = (method, route) => fetch(`http://127.0.0.1:${controlPort}${route}`, { method }).then((r) => r.json());
// The phone can show the fingerprint before its pair request reaches the computer, and the
// harness answers 409 when nothing is pending yet (#2899). Wait for the request, then approve it.
const approvePending = async () => {
  await until(
    async () => (await control("GET", "/status")).phones.some((phone) => phone.pending.length > 0),
    "the phone's pair request must reach the computer",
    30_000,
  );
  const response = await fetch(`http://127.0.0.1:${controlPort}/approve`, { method: "POST" });
  assert.ok(response.ok, `approve answered ${response.status}`);
};

const waitForMetrics = async (predicate, timeout = 15_000) => {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const metrics = await control("GET", "/metrics");
    if (predicate(metrics)) return metrics;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("Timed out waiting for synthetic PhoneLink history metrics.");
};

console.error("launching");
const { chromium } = await import("playwright-core");
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, args: ["--disable-features=LocalNetworkAccessChecks,PrivateNetworkAccessChecks,BlockInsecurePrivateNetworkRequests", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--mute-audio"] });
let failed = null;
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const page = await context.newPage();
  await context.addInitScript(() => {
    window.__phoneAudioPlayed = 0;
    window.__phoneMicTracks = [];
    const getUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (...args) => {
      const stream = await getUserMedia(...args);
      for (const track of stream.getTracks()) {
        const record = { track, stopCount: 0 };
        const stop = track.stop.bind(track);
        track.stop = () => {
          record.stopCount += 1;
          return stop();
        };
        window.__phoneMicTracks.push(record);
      }
      return stream;
    };
    const Native = window.AudioWorkletNode;
    window.AudioWorkletNode = class extends Native {
      constructor(...args) {
        super(...args);
        const post = this.port.postMessage.bind(this.port);
        this.port.postMessage = (message, ...rest) => {
          if (message?.type === "play") window.__phoneAudioPlayed += message.pcm.byteLength;
          return post(message, ...rest);
        };
      }
    };
  });
  const fetched = [];

  const network = [];
  page.on("console", (m) => m.type() === "error" && console.error("page:", m.text()));
  page.on("pageerror", (e) => console.error("pageerror:", e.message));

  const httpErrors = [];
  page.on("response", (response) => {
    if (response.status() >= 400) httpErrors.push({ status: response.status(), url: response.url() });
  });

  page.on("requestfailed", (request) => network.push({ failed: request.url(), reason: request.failure()?.errorText }));
  page.on("websocket", (socket) => {
    network.push({ websocket: socket.url() });
    socket.on("framesent", (frame) => network.push({ sent: frame.payload?.length ?? 0 }));
    socket.on("framereceived", (frame) => network.push({ received: frame.payload?.length ?? 0 }));
    socket.on("close", () => network.push({ websocket_closed: true }));
  });
  // The page keeps its https origin (so the browser sends the right Origin header);
  // its requests and websocket are mapped to the scratch relay on loopback.
  const relayRoute = async (route) => {
    const url = new URL(route.request().url());
    fetched.push(url.pathname);
    const response = await fetch(`http://127.0.0.1:${relayPort}${url.pathname}${url.search}`);
    const headers = Object.fromEntries(response.headers);
    // Test-only: allow the loopback socket this harness maps the relay's websocket to.
    if (headers["content-security-policy"])
      headers["content-security-policy"] = headers["content-security-policy"].replace("connect-src 'self'", `connect-src 'self' ws://127.0.0.1:${relayPort}`);
    await route.fulfill({ status: response.status, headers, body: Buffer.from(await response.arrayBuffer()) });
  };
  await page.route(`${origin}/**`, relayRoute);
  await context.addInitScript((port) => {
    const Native = window.WebSocket;
    window.WebSocket = class extends Native {
      constructor(url, protocols) {
        super(String(url).replace("wss://relay.example", `ws://127.0.0.1:${port}`), protocols);
      }
    };
  }, relayPort);
  // PHONE_E2E_SEED_LINK=1 pairs the way older loaders did (the raw seed in localStorage),
  // then relaunches with sealed keys allowed: the link moves into WebCrypto keys.
  const seedLink = process.env.PHONE_E2E_SEED_LINK === "1";
  let sealKeys = !seedLink;
  await context.exposeFunction("e2eSealKeys", () => sealKeys);
  await context.addInitScript(() => {
    const importKey = crypto.subtle.importKey.bind(crypto.subtle);
    crypto.subtle.importKey = async (format, ...rest) => {
      if (format === "pkcs8" && !(await window.e2eSealKeys())) throw new Error("older loader");
      return importKey(format, ...rest);
    };
  });
  const link = () =>
    page.evaluate(async () => {
      const identity = JSON.parse(localStorage.getItem("kollab.phonelink.identity.v1") ?? "null");
      const keys = await new Promise((resolve, reject) => {
        const open = indexedDB.open("kollab-phonelink-keys", 1);
        open.onupgradeneeded = () => open.result.createObjectStore("keys");
        open.onerror = () => reject(open.error);
        open.onsuccess = () => {
          const store = open.result.transaction("keys").objectStore("keys");
          const ids = store.getAllKeys();
          const record = store.get(identity?.id ?? "-");
          record.onerror = () => reject(record.error);
          record.onsuccess = () => {
            const value = record.result;
            resolve({ ids: ids.result.length, sign: value?.sign.extractable ?? null, box: value?.box.extractable ?? null });
            open.result.close();
          };
        };
      });
      return { seed: typeof identity?.seed === "string", key: identity?.key ?? null, ...keys };
    });
  const shot = async (name) => shots && (fs.mkdirSync(shots, { recursive: true }), page.screenshot({ path: path.join(shots, `${name}.png`) }));
  const readPhoneAppCache = () => page.evaluate(() => new Promise((resolve, reject) => {
    const open = indexedDB.open("kollab-phonelink-app", 1);
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const get = db.transaction("app").objectStore("app").get("current");
      get.onerror = () => reject(get.error);
      get.onsuccess = () => {
        const stored = get.result;
        db.close();
        resolve({
          manifestFiles: stored?.manifest?.files?.map((file) => file.name) ?? [],
          cachedFiles: Object.keys(stored?.files ?? {}),
        });
      };
    };
  }));
  const waitForSignedPhoneAppChunk = async (fragment) => {
    const cache = await until(async () => {
      const current = await readPhoneAppCache();
      return current.cachedFiles.some((file) => file.includes(fragment)) && current;
    }, `opening the ${fragment} view must cache its signed chunk`, 30_000);
    const name = cache.cachedFiles.find((file) => file.includes(fragment));
    assert.ok(name, `opening the ${fragment} view must cache its signed chunk`);
    assert.ok(cache.manifestFiles.includes(name), `${name} must be listed in the verified manifest`);
    return name;
  };

  console.error("page ready");
  const offer = await control("POST", "/offer");
  await page.goto(`${origin}/relay/v1/phone/#${offer.fragment}`);
  await page.getByText("Your Computer's Fingerprint").waitFor().catch(async (e) => { console.error("BODY:", await page.locator("body").innerText()); throw e; });
  const text = await page.locator("main").innerText();
  assert.match(text, /[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}/, "12-character pairing code");
  assert.ok(text.includes(offer.fingerprint), "phone shows the computer's fingerprint");
  const status = await control("GET", "/status");
  assert.equal(status.phones[0].fingerprint, offer.fingerprint, "computer and phone agree");
  await shot("phonelink-pairing-390");

  await approvePending();
  const appTransfer = await waitForMetrics((metrics) =>
    metrics.phone_app_completed > 0 || metrics.phone_app_errors.length > 0,
  );
  assert.deepEqual(appTransfer.phone_app_errors, [],
    `PhoneLink app transfer failed: ${JSON.stringify(appTransfer.phone_app_errors)}`);
  await page.locator("#root > *").first().waitFor({ timeout: Number(process.env.PHONE_E2E_TIMEOUT_MS ?? 60000) }).catch(async (error) => {
    console.error("APP BODY:", await page.locator("body").innerText());
    console.error("APP HTML:", (await page.locator("#root").innerHTML()).slice(0, 4_000));
    console.error("RELAY FETCHES:", JSON.stringify(fetched));
    console.error("NETWORK:", JSON.stringify(network));
    console.error("HOST STATUS:", JSON.stringify(await control("GET", "/status")));
    throw error;
  });
  const paired = await link();
  console.error("paired link:", JSON.stringify(paired));
  if (seedLink) {
    assert.equal(paired.seed, true, "an older loader's link keeps its raw seed");
    assert.equal(paired.sign, null, "and has no sealed keys");
  } else {
    assert.equal(paired.seed, false, "a new link stores no seed");
    assert.match(paired.key ?? "", /^[0-9a-f]{64}$/, "only its public key");
    assert.deepEqual([paired.sign, paired.box, paired.ids], [false, false, 1], "one link, non-extractable keys");
  }
  const historyViewport = page.locator('[data-slot="aui_thread-viewport"]');
  if (!(await historyViewport.count())) {
    await page.getByText("Synthetic PhoneLink History", { exact: true }).first().click();
  }
  await historyViewport.waitFor({ state: "visible", timeout: 15000 });
  await waitForMetrics((metrics) => metrics.command_reads > 0);
  await page.getByRole("textbox", { name: "Message input" }).fill("/voice");
  await page.getByText("Voice", { exact: true }).first().waitFor({ state: "visible" });
  await page.getByRole("textbox", { name: "Message input" }).fill("");
  await page.getByRole("button", { name: "Talk", exact: true }).click();
  await waitForMetrics((metrics) => metrics.voice_mic_frames >= 2 && metrics.voice_mic_nonzero);
  await page.waitForFunction(() => window.__phoneAudioPlayed > 0, null, { timeout: 15000 });
  await page.getByRole("button", { name: "Mute", exact: true }).waitFor();
  const beforeMute = await control("GET", "/metrics");
  await page.getByRole("button", { name: "Mute", exact: true }).click();
  await page.getByRole("button", { name: "Unmute", exact: true }).waitFor();
  await page.waitForFunction(() => window.__phoneMicTracks?.[0]?.stopCount > 0);
  const muteStarted = await waitForMetrics((metrics) =>
    metrics.voice_mic_silent_frames > beforeMute.voice_mic_silent_frames,
  );
  const playbackAtMuteStart = await page.evaluate(() => window.__phoneAudioPlayed);
  // 27 silence frames at the 200 ms PhoneLink cadence keep the call muted for at least 5.4 s.
  const mutedMetrics = await waitForMetrics((metrics) =>
    metrics.voice_mic_silent_frames >= muteStarted.voice_mic_silent_frames + 27,
  );
  assert.equal(mutedMetrics.voice_closes, beforeMute.voice_closes, "the muted call survives beyond the three-second watchdog");
  assert.equal(mutedMetrics.voice_mic_nonzero_frames, muteStarted.voice_mic_nonzero_frames,
    "no live microphone frames are sent during sustained mute");
  const playbackWhileMuted = await page.evaluate(() => window.__phoneAudioPlayed);
  assert.ok(playbackWhileMuted > playbackAtMuteStart, "assistant audio keeps playing while the microphone is muted");
  await shot("phonelink-call-muted-390");

  await page.getByRole("button", { name: "Unmute", exact: true }).click();
  await page.getByRole("button", { name: "Mute", exact: true }).waitFor();
  await page.waitForFunction(() => window.__phoneMicTracks?.length > 1 &&
    window.__phoneMicTracks[1].track.readyState === "live");
  const resumedMetrics = await waitForMetrics((metrics) =>
    metrics.voice_mic_nonzero_frames > mutedMetrics.voice_mic_nonzero_frames,
  );
  assert.ok(resumedMetrics.voice_mic_frames > mutedMetrics.voice_mic_frames, "the live mic resumes after unmute");
  await shot("phonelink-call-unmuted-390");
  await page.getByRole("button", { name: "Turn voice off" }).click();
  await waitForMetrics((metrics) => metrics.voice_closes > 0);
  const voiceMetrics = await control("GET", "/metrics");
  await page.getByRole("button", { name: "Talk", exact: true }).click();
  await waitForMetrics((metrics) => metrics.voice_mic_frames > voiceMetrics.voice_mic_frames);
  await page.getByRole("button", { name: "Turn voice off" }).click();
  const finalVoiceMetrics = await waitForMetrics((metrics) => metrics.voice_closes >= 2);
  console.error("PHONE_AUDIO_E2E", JSON.stringify({ micFrames: finalVoiceMetrics.voice_mic_frames, nonzero: finalVoiceMetrics.voice_mic_nonzero, closes: finalVoiceMetrics.voice_closes, playbackBytes: await page.evaluate(() => window.__phoneAudioPlayed) }));
  await page.getByText("synthetic-history-170", { exact: false }).first().waitFor({
    state: "attached",
    timeout: 15000,
  });
  const initialText = (await historyViewport.textContent()) ?? "";
  assert.ok(initialText.includes("synthetic-history-170"), "initial page starts at the newest 50-message window");
  assert.ok(!initialText.includes("synthetic-history-169"), "older messages wait for scroll-back");
  assert.ok(
    await page.locator('[data-slot="tool-fallback-trigger"]').count() > 0,
    "historical tool calls remain available in the thread",
  );
  assert.ok(!initialText.includes("SYNTHETIC_TOOL_OUTPUT_END"), "full tool output is not loaded eagerly");

  let chatMetrics = await waitForMetrics((metrics) => metrics.chat_stream_starts.length > 0);
  const firstSnapshot = chatMetrics.chat_stream_starts[0];
  assert.equal(firstSnapshot.rows, 50, "the initial chat snapshot is a bounded newest window");
  assert.equal(firstSnapshot.older, "170", "the snapshot carries a cursor for older rows");

  const cachedHistory = await page.evaluate(async () => {
    const databases = await indexedDB.databases();
    if (!databases.some((database) => database.name === "kollab-chat-rows-v1")) {
      return { exists: false, sessions: [] };
    }
    const database = await new Promise((resolve, reject) => {
      const request = indexedDB.open("kollab-chat-rows-v1");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    const sessions = await new Promise((resolve, reject) => {
      const transaction = database.transaction("sessions", "readonly");
      const request = transaction.objectStore("sessions").getAll();
      request.onsuccess = () => resolve(request.result.map((entry) => ({
        sessionId: entry.sessionId,
        rows: entry.rows.length,
        newestRow: entry.rows.at(-1)?.id,
      })));
      request.onerror = () => reject(request.error);
    });
    database.close();
    return { exists: true, sessions };
  });
  assert.ok(cachedHistory.exists, "chat rows use persistent IndexedDB, not only memory");
  assert.ok(cachedHistory.sessions.some((entry) => entry.sessionId === "synthetic-phone-history"));

  const cachedSession = cachedHistory.sessions.find((entry) => entry.sessionId === "synthetic-phone-history");
  assert.equal(cachedSession.rows, 50, "the saved chat stays within its row bound");
  assert.equal(cachedSession.newestRow, "synthetic-row-219");

  await historyViewport.evaluate((element) => { element.scrollTop = 0; });
  await historyViewport.hover({ position: { x: 40, y: 20 } });
  await page.mouse.wheel(0, -2500);
  chatMetrics = await waitForMetrics((metrics) =>
    metrics.row_reads.some((read) => read.before === "170"),
  );
  await page.getByText("synthetic-history-169", { exact: false }).first().waitFor({
    state: "attached",
    timeout: 15000,
  });

  const olderPage = chatMetrics.row_reads.find((read) => read.before === "170");
  assert.equal(olderPage.items, 50, "scroll-back loads one bounded older page");

  const expandToolResult = page.locator('[data-slot="tool-fallback-trigger"]').last();
  await expandToolResult.waitFor({ state: "visible", timeout: 15000 });
  await expandToolResult.scrollIntoViewIfNeeded();
  await expandToolResult.click();
  try {
    await page.waitForFunction(() =>
      document.querySelector('[data-slot="chat-stream-tool-output-preview"] pre')?.textContent?.includes("SYNTHETIC_TOOL_OUTPUT_START"),
      null,
      { timeout: 15000 },
    );
  } catch (error) {
    console.error("TOOL RESULT HTML:", await page.locator('[data-slot="tool-fallback-result"]').last().innerHTML());
    console.error("TOOL PAGE TEXT:", (await historyViewport.textContent())?.slice(-2_000));
    console.error("TOOL METRICS:", JSON.stringify(await control("GET", "/metrics")));
    throw error;
  }
  // Expanding the card is the trigger: the full output loads with no second click.
  await page.waitForFunction(() =>
    document.querySelector('[data-slot="chat-stream-tool-output-preview"] pre')?.textContent?.includes("SYNTHETIC_TOOL_OUTPUT_END"),
    null,
    { timeout: 60000 },
  );
  chatMetrics = await waitForMetrics((metrics) => metrics.tool_output_reads.length > 0);
  assert.ok(chatMetrics.tool_output_reads.length > 0, "expanding a tool requests the large output lazily");
  assert.ok(chatMetrics.tool_output_reads.length > 1, "large output is loaded in bounded chunks");


  await page.waitForTimeout(1500);
  const scripts = fetched.filter((p) => p.endsWith(".js") || p.endsWith(".gz"));
  assert.deepEqual([...new Set(scripts)], ["/relay/v1/phone/loader.js"], "relay supplied only the loader");
  assert.ok(await page.evaluate(() => [...document.querySelectorAll("style")].some((style) => style.textContent.length > 1000)), "app styles ran");
  await shot("phonelink-app-390");
  const initialAppCache = await readPhoneAppCache();
  const signedCodeChunk = initialAppCache.manifestFiles.find((name) => name.includes("CodeEditorView"));
  const signedTerminalChunk = initialAppCache.manifestFiles.find((name) => name.includes("TerminalView"));
  assert.ok(signedCodeChunk, "the host-signed manifest lists the Code view chunk");
  assert.ok(signedTerminalChunk, "the host-signed manifest lists the Terminal view chunk");
  assert.ok(!initialAppCache.cachedFiles.includes(signedCodeChunk), "Code stays unloaded during phone app boot");
  assert.ok(!initialAppCache.cachedFiles.includes(signedTerminalChunk), "Terminal stays unloaded during phone app boot");
  for (const [w, h] of [[820, 1180], [1280, 800]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(400);
    await shot(`phonelink-app-${w}`);
  }
  await page.getByTestId("code-tab").click();
  assert.equal(await waitForSignedPhoneAppChunk("CodeEditorView"), signedCodeChunk);
  const afterCodeCache = await readPhoneAppCache();
  assert.ok(!afterCodeCache.cachedFiles.includes(signedTerminalChunk), "opening Code does not load Terminal");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot("phonelink-code-390");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.getByTestId("terminal-tab").click();
  assert.equal(await waitForSignedPhoneAppChunk("TerminalView"), signedTerminalChunk);
  console.log("PHONE_APP_CHUNKS", JSON.stringify({ code: signedCodeChunk, terminal: signedTerminalChunk }));
  const attachedTerminal = page.locator('[data-terminal-view][data-status="attached"]');
  await attachedTerminal.waitFor();
  await waitForMetrics((metrics) => metrics.terminal_active === 1);
  await page.setViewportSize({ width: 390, height: 844 });
  const terminalSidebar = page.getByRole("button", { name: "Terminals sidebar", exact: true });
  if (await terminalSidebar.getAttribute("aria-pressed") === "false") await terminalSidebar.click();
  await page.getByRole("button", { name: "New terminal", exact: true }).click();
  await waitForMetrics((metrics) => metrics.terminal_active === 2);
  for (const terminalNumber of [1, 2]) {
    const tab = page.getByRole("tab", { name: `Terminal ${terminalNumber}`, exact: true });
    await tab.click();
    await attachedTerminal.waitFor();
    await terminalSidebar.click();
    await page.locator(".xterm-rows:visible").getByText(
      `phone-terminal-${terminalNumber} ready`, { exact: false },
    ).waitFor();
    if (terminalNumber === 1) await terminalSidebar.click();
  }
  await shot("phonelink-terminals-390");
  console.log("TERMINAL_E2E two concurrent tabs attached over the push channel");
  const seen = (await control("GET", "/status")).phones[0].last_seen;
  assert.ok(seen > 0, "computer records when the phone was last seen");

  // Next launch: no fragment, nothing new from the relay but the loader.
  sealKeys = true;
  fetched.length = 0;
  const streamsBeforeReopen = (await control("GET", "/metrics")).chat_stream_starts.length;
  await page.goto(`${origin}/relay/v1/phone/`);
  await page.locator("#root > *").first().waitFor({ timeout: Number(process.env.PHONE_E2E_TIMEOUT_MS ?? 60000) }).catch(async (error) => {
    console.error("APP BODY:", await page.locator("body").innerText());
    console.error("APP HTML:", (await page.locator("#root").innerHTML()).slice(0, 4_000));
    console.error("RELAY FETCHES:", JSON.stringify(fetched));
    console.error("NETWORK:", JSON.stringify(network));
    console.error("HOST STATUS:", JSON.stringify(await control("GET", "/status")));
    throw error;
  });
  assert.ok(fetched.every((p) => !p.endsWith(".gz")), "relaunch uses the verified copy on the phone");
  const relaunched = await link();
  console.error("relaunched link:", JSON.stringify(relaunched));
  assert.equal(relaunched.seed, false, "the relaunched link stores no seed");
  assert.match(relaunched.key ?? "", /^[0-9a-f]{64}$/);
  if (!seedLink) assert.equal(relaunched.key, paired.key, "the same link");
  assert.deepEqual([relaunched.sign, relaunched.box, relaunched.ids], [false, false, 1], "sealed, non-extractable");

  await page.getByText("synthetic-history-170", { exact: false }).first().waitFor({
    state: "attached",
    timeout: 15000,
  });

  chatMetrics = await waitForMetrics((metrics) => metrics.chat_stream_starts.length > streamsBeforeReopen);
  const reopenedNewestRowCount = await page.getByText("synthetic-history-170", { exact: false }).count();
  assert.equal(reopenedNewestRowCount, 1, "reopening replaces the cached window without duplicating rows");

  // A modified copy on the phone. Online, the computer's signed app replaces it.
  const tamper = () =>
    page.evaluate(
      () =>
        new Promise((resolve) => {
          const open = indexedDB.open("kollab-phonelink-app", 1);
          open.onsuccess = () => {
            const store = open.result.transaction("app", "readwrite").objectStore("app");
            const get = store.get("current");
            get.onsuccess = () => {
              get.result.files["phone-app.js.gz"][10] ^= 1;
              store.put(get.result, "current").onsuccess = () => resolve(true);
            };
          };
        }),
    );
  const damaged = () =>
    page.evaluate(
      () =>
        new Promise((resolve) => {
          const open = indexedDB.open("kollab-phonelink-app", 1);
          open.onsuccess = () => {
            const get = open.result.transaction("app").objectStore("app").get("current");
            get.onsuccess = () => crypto.subtle.digest("SHA-256", get.result.files["phone-app.js.gz"]).then((d) => {
              const hex = [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
              resolve(get.result.manifest.files.find((f) => f.name === "phone-app.js.gz").sha256 !== hex);
            });
          };
        }),
    );
  await tamper();
  assert.equal(await damaged(), true);
  await page.goto(`${origin}/relay/v1/phone/`);
  await page.locator("#root > *").first().waitFor({ timeout: Number(process.env.PHONE_E2E_TIMEOUT_MS ?? 60000) }).catch(async (error) => {
    console.error("APP BODY:", await page.locator("body").innerText());
    console.error("APP HTML:", (await page.locator("#root").innerHTML()).slice(0, 4_000));
    console.error("RELAY FETCHES:", JSON.stringify(fetched));
    console.error("NETWORK:", JSON.stringify(network));
    console.error("HOST STATUS:", JSON.stringify(await control("GET", "/status")));
    throw error;
  });
  assert.equal(await damaged(), false, "online launch replaced the damaged copy with the computer's signed app");

  // Damaged and the computer unreachable: nothing runs.
  // The page from the online launch above stays open and saves lazily loaded chunks, and each
  // save writes its verified copy back (#2894). Damage the copy as the next launch starts instead.
  await page.addInitScript(() => {
    window.WebSocket = class { constructor() { throw new Error("computer out of reach"); } };
    const open = indexedDB.open("kollab-phonelink-app", 1);
    open.onsuccess = () => {
      const store = open.result.transaction("app", "readwrite").objectStore("app");
      const get = store.get("current");
      get.onsuccess = () => {
        get.result.files["phone-app.js.gz"][10] ^= 1;
        store.put(get.result, "current");
      };
    };
  });
  await page.goto(`${origin}/relay/v1/phone/`);
  await page.getByText("did not match its signature").waitFor({ timeout: 20000 });
  assert.equal(await page.locator("#root > *").count(), 0, "tampered copy did not run");
  await shot("phonelink-refused-390");

  // #1967: the link is removed on the computer. Inside the phone app the saved app still
  // opens, its reconnect bar leads to the link screen, and a new QR code links it again.
  const launchTimeout = Number(process.env.PHONE_E2E_TIMEOUT_MS ?? 60000);
  const phone = await context.newPage();
  await phone.route(`${origin}/**`, relayRoute);
  await phone.addInitScript(() => {
    window.__KOLLAB_APP__ = { relink() { window.__e2eRelinked = true; } };
  });
  await phone.goto(`${origin}/relay/v1/phone/`);
  await phone.locator("#root > *").first().waitFor({ timeout: launchTimeout });
  await control("DELETE", `/phones/${offer.id}`);
  assert.equal((await control("GET", "/status")).phones.length, 0, "the computer forgot the phone");
  await phone.goto("about:blank");
  await phone.goto(`${origin}/relay/v1/phone/`);
  const scan = phone.locator("#kollab-phone-shell").getByRole("button", { name: "Scan QR Code" });
  await scan.waitFor({ timeout: launchTimeout });
  assert.match(
    await phone.locator('#kollab-phone-shell [role="status"]').innerText(),
    /^Reconnecting to your computer/,
    "a removed phone waits on the reconnect bar",
  );
  await phone.locator("#root > *").first().waitFor({ timeout: launchTimeout });
  if (shots) await phone.screenshot({ path: path.join(shots, "phonelink-removed-390.png") });
  await scan.click();
  assert.equal(await phone.evaluate(() => window.__e2eRelinked), true, "Scan QR Code opens the app's link screen");
  const again = await control("POST", "/offer");
  await phone.goto("about:blank");
  await phone.goto(`${origin}/relay/v1/phone/#${again.fragment}`);
  await phone.getByText("Your Computer's Fingerprint").waitFor();
  await approvePending();
  await phone.locator("#root > *").first().waitFor({ timeout: launchTimeout }).catch(async (error) => {
    console.error("RELINK BODY:", (await phone.locator("body").innerText()).slice(0, 1500));
    console.error("RELINK STATUS:", JSON.stringify(await control("GET", "/status")));
    throw error;
  });
  await scan.waitFor({ state: "detached", timeout: launchTimeout });
  const relinked = (await control("GET", "/status")).phones;
  assert.equal(relinked.length, 1, "the computer has one linked phone again");
  assert.equal(relinked[0].id, again.id, "the new QR code replaced the removed link");
  if (shots) await phone.screenshot({ path: path.join(shots, "phonelink-relinked-390.png") });

  // #3081: the linked phone manages PhoneLink through the relay with the engine's own routes.
  // It reads the computer's phones, approves a second phone from Settings > PhoneLink, sees
  // that approval logged as made from a phone, and opens the network Halt panel.
  const engineFetch = (route, init = {}) => phone.evaluate(async ([route, init]) => {
    try {
      const response = await fetch(`/engine${route}`, init);
      return { status: response.status, body: await response.text() };
    } catch (error) {
      return { error: String(error?.message ?? error) };
    }
  }, [route, init]);
  const listed = await engineFetch("/phonelink");
  assert.equal(listed.status, 200, `a linked phone reads PhoneLink: ${JSON.stringify(listed)}`);
  assert.ok(JSON.parse(listed.body).phones.some((item) => item.id === again.id), "the phone sees itself");
  const reviewInvite = await engineFetch("/phonelink/review-invite", { method: "POST" });
  assert.match(reviewInvite.error ?? "", /only on the computer/, "the review invite stays on the computer");

  const secondContext = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  await secondContext.addInitScript((port) => {
    const Native = window.WebSocket;
    window.WebSocket = class extends Native {
      constructor(url, protocols) {
        super(String(url).replace("wss://relay.example", `ws://127.0.0.1:${port}`), protocols);
      }
    };
  }, relayPort);
  const second = await secondContext.newPage();
  await second.route(`${origin}/**`, relayRoute);
  const secondOffer = await control("POST", "/offer");
  await second.goto(`${origin}/relay/v1/phone/#${secondOffer.fragment}`);
  await second.getByText("Your Computer's Fingerprint").waitFor();
  await until(
    async () => (await control("GET", "/status")).phones.some((item) => item.id === secondOffer.id && item.pending.length > 0),
    "the second phone's pair request must reach the computer",
    30_000,
  );
  await phone.getByRole("button", { name: /sidebar/i }).first().click().catch(() => {});
  await phone.getByRole("button", { name: "Settings" }).first().click();
  await phone.getByRole("button", { name: "PhoneLink" }).click();
  await phone.getByRole("button", { name: "Approve Phone" }).click({ timeout: 30_000 });
  await until(
    async () => (await control("GET", "/status")).phones.some((item) => item.id === secondOffer.id && item.linked),
    "the phone's approval must link the second phone",
    30_000,
  );
  if (shots) await phone.screenshot({ path: path.join(shots, "phonelink-approved-from-phone-390.png") });
  const history = JSON.parse((await engineFetch("/phonelink/events")).body);
  const approval = JSON.stringify(history).includes('"client_kind":"phone"');
  assert.ok(approval, `the approval is logged as made from a phone: ${JSON.stringify(history).slice(0, 800)}`);
  const halt = await engineFetch(`/network/halt/connect-halt?folder=${encodeURIComponent(path.join(scratch, "s"))}`);
  assert.ok(!halt.error, `the phone reaches the Halt panel: ${JSON.stringify(halt)}`);
  console.error("PHONE_MANAGE_E2E", JSON.stringify({ listed: listed.status, haltStatus: halt.status, haltBody: halt.body?.slice(0, 300) }));
  await secondContext.close();
  await control("DELETE", `/phones/${secondOffer.id}`);
  await control("DELETE", `/phones/${again.id}`);
  assert.ok(
    httpErrors.every((error) => error.url.endsWith("/update/check")),
    `unexpected HTTP errors: ${JSON.stringify(httpErrors)}`,
  );
  const lazyOutputBytes = chatMetrics.tool_output_reads.reduce(
    (total, read) => total + read.bytes,
    0,
  );
  console.log("CHAT_STREAM_E2E", JSON.stringify({
    initialRows: firstSnapshot.rows,
    olderPages: chatMetrics.row_reads.length,
    lazyOutputBytes,
    reopenedSnapshots: chatMetrics.chat_stream_starts.length - streamsBeforeReopen,
    reopenedDuplicates: reopenedNewestRowCount - 1,
  }));
  console.log("PASS phonelink browser e2e");
} catch (error) {
  failed = error;
} finally {
  await browser.close();
  harness.kill();
  fs.rmSync(scratch, { recursive: true, force: true });
}
if (failed) {
  console.error(failed);
  process.exit(1);
}
