// Mocked browser proof: retain voice activity during a failed poll, without a live engine.
// npm run build && node tests/issue-2091-voice-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures } from "./learn-browser-acceptance.mjs";

const output = path.resolve(process.argv[2] ?? "voice-proof");
mkdirSync(output, { recursive: true });
const dist = path.resolve("dist");
const origin = "http://kollab.test";
const session = { session_id: "voice-proof", name: "Voice proof", agent: "default", identity: "local-coder", profile: "default", workspace: "/learn-demo", external: false };
const fixtures = makeFixtures({ sessions: [session], liveAgents: [{ name: "local-coder", agent_id: "voice-proof", state: "idle", current_task: "", solo: false, project: "/learn-demo" }] });
const browser = await launchAcceptanceBrowser();
const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
let reads = 0;
let notifyFailure;
const failure = new Promise((resolve) => { notifyFailure = resolve; });
try {
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
  });
  const page = await context.newPage();
  await page.routeWebSocket(/.*/, (socket) => socket.close());
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith("/commands")) return route.fulfill({ json: { session_id: "voice-proof", commands: [{ name: "voice", description: "Voice", enabled: true }] } });
    if (url.pathname.endsWith("/voice-state")) {
      reads += 1;
      if (reads <= 2) return route.fulfill({ json: { voice_requested: true, voice_activity: { stage: "listening", heard: "Hello there" } } });
      await route.fulfill({ status: 503, json: { detail: "Unavailable" } });
      if (reads === 3) notifyFailure();
      return;
    }
    if (["fetch", "xhr"].includes(request.resourceType())) return fixtures.respond(route);
    if (url.origin !== origin) return route.abort();
    const relative = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    const file = path.resolve(dist, relative);
    if (!file.startsWith(`${dist}${path.sep}`)) return route.abort();
    const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
    try { return route.fulfill({ contentType: types[path.extname(file)] ?? "application/octet-stream", body: readFileSync(file) }); }
    catch { return route.abort(); }
  });
  await page.goto(origin, { waitUntil: "domcontentloaded" });
  try { await page.getByText("Heard “Hello there”").waitFor({ timeout: 90000 }); }
  catch (error) { throw new Error(`${error.message}; reads=${reads}; body=${(await page.locator("body").innerText()).slice(0, 1000)}`); }
  await failure;
  assert.ok(reads >= 3, "a voice poll must fail before the screenshot");
  await page.getByText("Heard “Hello there”").waitFor();
  await page.screenshot({ path: path.join(output, "issue-2091-voice-retry.png") });
  console.log("Voice retry browser proof passed: issue-2091-voice-retry.png");
} finally {
  await context.close();
  await browser.close();
}
