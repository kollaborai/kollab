// Issue #1028: the bundled Hello plugin in the built web app at 1440, 820 and 390 px wide, and ?plugins=off.
// Run from the frontend folder: npm run test:e2e:plugins
// Browser: CHROME_PATH if set, else playwright-core's chromium.
// PLUGIN_BUILD_OUT keeps the build folder; without it a temp folder is built and removed after the run.
// PLUGIN_SCREENSHOTS writes hello-<width>.png into that folder. PLUGIN_DESKTOP_ONLY=1 runs only the 1440px desktop flow.
// The app is the production build (scripts/build.mjs), served by a local Node server that sends the production
// CSP for its import map. /api and /engine are fakes. Hello's manifest and bundle are read from bundles/plugins/hello.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const helloRoot = path.resolve(frontendRoot, "../../../bundles/plugins/hello");
let buildOut;
const screenshots = process.env.PLUGIN_SCREENSHOTS ? path.resolve(process.env.PLUGIN_SCREENSHOTS) : null;
const mime = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
  ".wasm": "application/wasm",
};

const manifest = JSON.parse(readFileSync(path.join(helloRoot, "kollab-plugin.json"), "utf8"));
const helloJs = readFileSync(path.join(helloRoot, "web/dist/index.js"));
const helloCss = readFileSync(path.join(helloRoot, "web/dist/index.css"));
const brokenJs = Buffer.from("throw new Error();\n");
const plugin = {
  id: manifest.id,
  name: manifest.name,
  version: manifest.version,
  kind: "built-in",
  source: "bundled",
  commit: null,
  enabled: true,
  shadowed: false,
  state: "ok",
  error: null,
  web: { entry: manifest.web.entry, style: manifest.web.style, hash: sha256(helloJs, "hex") },
  contributes: manifest.contributes,
  services: Object.keys(manifest.services ?? {}).map((name) => ({
    name,
    state: "stopped",
    desired: "stopped",
    pid: null,
    since: null,
    restarts: 0,
    heartbeat: null,
    error: null,
  })),
  uses: manifest.uses ?? [],
  granted: [],
};
const brokenPlugin = {
  ...plugin,
  id: "broken",
  name: "Broken Plugin",
  web: { entry: "web/dist/index.js", style: null, hash: sha256(brokenJs, "hex") },
  contributes: {
    menu: [{ id: "broken-page", label: "Broken Plugin", open: { page: "broken-page" } }],
  },
  services: [],
  uses: [],
};
const candidateRoot = process.env.MANUCRAFT_HANDOFF_ROOT ? path.resolve(process.env.MANUCRAFT_HANDOFF_ROOT) : null;
const candidateManifest = candidateRoot ? JSON.parse(readFileSync(path.join(candidateRoot, "kollab-plugin.json"), "utf8")) : null;
const candidate = candidateManifest ? {
  ...plugin, id: "manucraft@dev", name: candidateManifest.name, version: candidateManifest.version,
  kind: "dev", source: candidateRoot, services: [],
  web: { ...candidateManifest.web, hash: sha256(readFileSync(path.join(candidateRoot, candidateManifest.web.entry)), "hex") },
  contributes: candidateManifest.contributes, uses: candidateManifest.uses, granted: candidateManifest.uses,
} : null;
const candidateInputs = [];
const creatorRoot=path.resolve(process.env.CREATOR_FIXTURE_ROOT);
const privateRead = process.env.MANUCRAFT_READONLY_WORKSPACE;
// Optional real candidate engine proof uses the scratch token produced by the fixture's normal auth.
const realEngineFixture = process.env.MANUCRAFT_REAL_ENGINE_FIXTURE;
const realEnginePort = realEngineFixture ? Number(readFileSync(path.join(realEngineFixture,"engine-port"),"utf8")) : null;
const realEngineToken = realEngineFixture ? readFileSync(path.join(realEngineFixture,"home/.kollab/engine.token"),"utf8").trim() : null;
function realEngineProxy(pathname, req, res) {
  const proxy = http.request({hostname:"127.0.0.1",port:realEnginePort,path:pathname,
    method:req.method,headers:{Authorization:`Bearer ${realEngineToken}`,"Content-Type":"application/json",
      ...(req.headers["x-kollab-workspace-view"] ? {"X-Kollab-Workspace-View":req.headers["x-kollab-workspace-view"]} : {})}}, reply => {
    res.writeHead(reply.statusCode, {"content-type":reply.headers["content-type"] ?? "application/json"});
    reply.pipe(res);
  });
  proxy.on("error", () => send(res,502,"application/json",'{"detail":"fixture engine unavailable"}'));
  req.pipe(proxy);
}
function recordedCandidateInputs() {
  const file = realEngineFixture ? path.join(realEngineFixture,"rpc.jsonl") : null;
  if (!file) return candidateInputs;
  return existsSync(file) ? readFileSync(file,"utf8").trim().split("\n").filter(Boolean).map(line=>JSON.parse(line)) : [];
}
let pluginEntries = candidate ? [candidate] : [plugin];
const pluginEventStreams = new Set();
const chatStreams = new Set();
let chatStreamRequests = 0;
const sessions = {
  sessions: [
    {
      session_id: "fixture-session",
      name: "Fixture Session",
      agent: "coder",
      identity: "local-coder",
      profile: "default",
      workspace: privateRead ?? path.join(realEngineFixture,"workspace"),
      external: false,
    },
    { session_id: "other-fixture-session", name: "Fixture Session B", agent: "coder-b", identity: "local-coder-b", profile: "default", workspace: path.join(realEngineFixture,"other"), external:false },
  ],
  network: { device: "test", remote: [] },
  offline: [],
  hidden: [],
};
// The chat's one stream (docs/specs/webui-chat-single-stream.md): an empty conversation, held open like the engine's.
const chatSnapshot = {
  seq: 0,
  conversation_uid: "fixture-conversation",
  generation: "fixture-generation",
  type: "snapshot",
  data: { rows: [], next_seq: 1, older: null, turns: [], inputs: [] },
};
if(privateRead) sessions.sessions.splice(1,1);
const emptyEngine = {
  sessions: [],
  profiles: [],
  agents: [],
  live: [],
  bundles: [],
  variants: {},
  roles: [],
  libraries: [],
  sections: [],
  identities: [],
  teams: [],
  models: [],
  commands: [],
  network: { device: "", remote: [] },
  offline: [],
  hidden: [],
  order: [],
};

const problems = [];
let pluginListRequests = 0;
let pluginLoadRequests = 0;
let indexBytes;
let pageCsp;
let origin;
let server;
let browser;
const cssWarning = 'Plugin CSS has selectors outside [data-plugin="hello"]: button';
const cssWarningJob = {
  job_id: "css-warning-review",
  status: "ready",
  action: "install",
  plugin_id: "hello",
  commit: "a".repeat(40),
  files_sha256: "b".repeat(64),
  source: "https://example.invalid/plugin",
  manifest: { id: "hello", name: "Hello", uses: [] },
  css_warning: cssWarning,
};

function sha256(bytes, encoding) {
  return createHash("sha256").update(bytes).digest(encoding);
}

function send(res, status, type, body, headers = {}) {
  res.writeHead(status, { "content-type": type, ...headers });
  res.end(body);
}

function sendJson(res, body) {
  send(res, 200, "application/json", JSON.stringify(body));
}

function setPluginEntries(entries) {
  pluginEntries = entries;
  const event = `data: ${JSON.stringify({ topic: "plugins-changed" })}\n\n`;
  for (const stream of pluginEventStreams) {
    if (!stream.destroyed) stream.write(event);
  }
}

/** The routes the app reads at boot and the plugin's own files. Returns false for any other path. */
function engine(url, req, res) {
  const { pathname } = url;
  if (pathname.startsWith("/plugins/") || pathname === "/engine/plugins/events") pluginLoadRequests += 1;
  if (pathname === "/api/config") {
    sendJson(res, { engine_url: "/engine", ...(candidate ? {engine_version: "0.36.0"} : {}) });
    return true;
  }
  if (pathname === "/engine/update/check") {
    sendJson(res, {
      current_version: "0.0.1",
      available: false,
      status: "current",
      release: null,
      checked_at: null,
      last_successful_check: null,
      retry_after_seconds: null,
      retry_at: null,
      retry_reason: null,
      notes: [],
    });
    return true;
  }
  if (/^\/engine\/plugins\/generated-[a-f0-9]{24}@dev\/api\/layout-state$/.test(pathname)) {
    realEngineProxy(req.url.slice("/engine".length),req,res);return true;
  }
  if (/^\/plugins\/generated-[a-f0-9]{24}@dev\/web\/(?:index\.js|index\.css|layout\.json)$/.test(pathname)) {
    realEngineProxy("/fixture-web"+pathname,req,res);return true;
  }
  if (pathname.startsWith("/plugins/create-plugin/web/")) {
    realEngineProxy("/fixture-web"+pathname,req,res);return true;
  }
  if (pathname.startsWith("/engine/plugins/create-plugin/")) {
    realEngineProxy(req.url.slice("/engine".length),req,res);return true;
  }
  if (candidate && pathname.startsWith("/plugins/manucraft@dev/web/")) {
    const name = pathname.slice("/plugins/manucraft@dev/web/".length);
    if (!["index.js", "index.css", "config-editor.js", "config-model.js", "workspace-schema.js", "setup-handoff.js"].includes(name)) {
      send(res, 404, "text/plain", "not found"); return true;
    }
    send(res, 200, mime[path.extname(name)], readFileSync(path.join(candidateRoot, "web/dist", name)));
    return true;
  }
  if (candidate && pathname === "/engine/agents") {
    sendJson(res, { agents: [], live: [{name:"local-coder", agent_id:"fixture-agent", state:"idle", current_task:"", solo:true, project:privateRead ?? path.join(realEngineFixture,"workspace"), version:"0.36.0"},{name:"local-coder-b",agent_id:"fixture-agent-b",state:"idle",current_task:"",solo:true,project:path.join(realEngineFixture,"other"),version:"0.36.0"}] });
    return true;
  }
  if (candidate && realEngineFixture &&
      /^\/engine\/plugins\/manucraft@dev\/(?:workspace-view(?:\/[A-Za-z0-9_-]+)?|workspace-review|api\/(?:workspace|chapter|review\/(?:status|start|answer|apply|cancel)))$/.test(pathname)) {
    realEngineProxy(pathname.slice("/engine".length),req,res);
    return true;
  }
  if (candidate && pathname === "/engine/sessions/fixture-session/inputs" && req.method === "POST") {
    if (privateRead) { send(res,403,"application/json","{}"); return true; }
    if (realEngineFixture) {
      realEngineProxy("/sessions/fixture-session/inputs",req,res);
      return true;
    }
    let body = "";
    req.on("data", chunk => body += chunk);
    req.on("end", () => { candidateInputs.push(JSON.parse(body)); sendJson(res, {accepted:true}); });
    return true;
  }
  if (pathname === "/plugins/hello/web/index.js") {
    send(res, 200, mime[".js"], helloJs);
    return true;
  }
  if (pathname === "/plugins/hello/web/index.css") {
    send(res, 200, mime[".css"], helloCss);
    return true;
  }
  if (pathname === "/plugins/broken/web/index.js") {
    send(res, 200, mime[".js"], brokenJs);
    return true;
  }
  if (pathname === "/engine/plugins" && req.method === "GET") {
    pluginListRequests += 1;
    if (realEngineFixture) {
      realEngineProxy("/plugins",req,res);
      return true;
    }
    sendJson(res, { schema: 1, server_time: Math.floor(Date.now() / 1000), plugins: pluginEntries });
    return true;
  }
  if (pathname === "/engine/plugins/install" && req.method === "POST") {
    sendJson(res, cssWarningJob);
    return true;
  }
  if (pathname === "/engine/plugins/jobs/css-warning-review" && req.method === "GET") {
    sendJson(res, cssWarningJob);
    return true;
  }
  if (pathname === "/engine/plugins/events") {
    res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    res.write(": open\n\n");
    pluginEventStreams.add(res);
    res.on("close", () => pluginEventStreams.delete(res));
    return true;
  }
  if (pathname === "/engine/sessions") {
    sendJson(res, sessions);
    return true;
  }
  if (/^\/engine\/sessions\/(?:fixture-session|other-fixture-session)\/stream$/.test(pathname)) {
    chatStreamRequests += 1;
    res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    res.write(`data: ${JSON.stringify(chatSnapshot)}\n\n`);
    chatStreams.add(res);
    res.on("close", () => chatStreams.delete(res));
    return true;
  }
  if (pathname.startsWith("/api/")) {
    sendJson(res, { available: false });
    return true;
  }
  if (pathname.startsWith("/engine/")) {
    sendJson(res, emptyEngine);
    return true;
  }
  return false;
}

function staticFile(pathname, res) {
  const file = path.join(buildOut, decodeURIComponent(pathname));
  if (!file.startsWith(buildOut + path.sep) || !existsSync(file) || !statSync(file).isFile()) return false;
  send(res, 200, mime[path.extname(file)] ?? "application/octet-stream", readFileSync(file));
  return true;
}

function serve(req, res) {
  try {
    const url = new URL(req.url ?? "/", "http://127.0.0.1");
    if (engine(url, req, res)) return;
    if (!url.pathname.endsWith(".html") && staticFile(url.pathname, res)) return;
    // Every other path is the app's page; the app reads its own routes such as /plugin?id=...
    send(res, 200, mime[".html"], indexBytes, { "content-security-policy": pageCsp });
  } catch (error) {
    problems.push(`request ${req.url ?? "/"} failed: ${String(error)}`);
    send(res, 400, "text/plain; charset=utf-8", "bad request");
  }
}

/** A malformed path makes serve() fail. The body must stay generic, and the error must reach problems. */
async function assertMalformedPathIsGeneric(port) {
  const recorded = problems.length;
  const reply = await new Promise((resolve, reject) => {
    const request = http.get({ host: "127.0.0.1", port, path: "/%" }, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk) => (body += chunk));
      response.on("end", () => resolve({ status: response.statusCode, body }));
    });
    request.on("error", reject);
  });
  assert.equal(reply.status, 400, "a malformed path is refused");
  assert.equal(reply.body, "bad request", "a malformed path gets a generic body, not the server error text");
  assert.equal(problems.length, recorded + 1, "the fixture server records the malformed path error for this suite");
  problems.length = recorded; // this probe's error is expected, so it does not fail the suite
}

async function openApp(width, height, { route = "/", touch = false, record = false } = {}) {
  const context = await browser.newContext({ viewport: { width, height }, hasTouch: touch,
    ...(record&&process.env.CREATOR_RECORD_BROWSER==="1"? {recordVideo:{dir:path.join(realEngineFixture,"videos"),size:{width,height}}}: {}) });
  const page = await context.newPage();
  page.on("console", message=>{if(["error","warning"].includes(message.type())) console.log("CHROME",message.text());});
  page.on("pageerror", (error) => problems.push(`${width}px page error: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error" && /Content Security Policy/.test(message.text())) {
      problems.push(`${width}px ${message.text()}`);
    }
  });
  if (touch) {
    const cdp = await context.newCDPSession(page);
    await cdp.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
  }
  // The app has booted once its passive update check answers. A current release shows no
  // notice on a passive load (#3048), so the check's response is the signal, not a banner.
  const updateChecked = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/engine/update/check",
    { timeout: 10_000 },
  );
  await page.goto(`${origin}${route}`, { waitUntil: "domcontentloaded" });
  await updateChecked;
  return { context, page };
}

async function assertFits(page, label) {
  const widths = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth,
    client: document.documentElement.clientWidth,
  }));
  assert.ok(widths.scroll <= widths.client, `${label}: page is ${widths.scroll}px wide in a ${widths.client}px viewport`);
}

async function assertTouchTarget(locator, label) {
  const box = await locator.boundingBox();
  assert.ok(box, `${label} is not on screen`);
  assert.ok(box.width >= 44 && box.height >= 44, `${label} is ${Math.round(box.width)}x${Math.round(box.height)}, below 44x44`);
}

async function screenshot(page, width) {
  if (!screenshots) return;
  mkdirSync(screenshots, { recursive: true });
  await page.screenshot({ path: path.join(screenshots, `hello-${width}.png`) });
}

async function clickPluginControl(page, locator, label) {
  await locator.waitFor({ state: "visible", timeout: 30000 });
  await locator.evaluate((element) => new Promise((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(resolve));
  }));
  const box = await locator.boundingBox();
  assert.ok(box, `${label} is on screen before clicking`);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
}

async function showHelloView(page, panel) {
  const button = panel.getByRole("button", { name: "Hello View", exact: true });
  await clickPluginControl(page, button, "Hello View");
  await page.getByText("Hello from your plugin!", { exact: true }).waitFor({ timeout: 5000 });
}

async function privateReadFlow() {
  assert.ok(realEngineFixture && privateRead && screenshots, "Private read requires isolated fixture paths");
  const {context,page}=await openApp(1440,900);
  try {
    const panel=page.getByRole("complementary",{name:"Session Controls"});
    await panel.waitFor({timeout:10000});
    const loaded=page.waitForResponse(r=>new URL(r.url()).pathname==="/engine/plugins/manucraft@dev/api/workspace",{timeout:15000});
    await clickPluginControl(page,panel.getByRole("button",{name:"ManuCraft",exact:true}).first(),"ManuCraft view");
    assert.equal((await loaded).status(),200,"Private workspace metadata read status");
    await page.locator(".mc-status").filter({hasNotText:"Refreshing workspace"}).waitFor();
    const chapterId=process.env.MANUCRAFT_READONLY_CHAPTER_ID;
    if(chapterId) {
      if(!/^[A-Za-z0-9_.-]+$/.test(chapterId)) throw new Error("Invalid chapter ID");
      const read=page.waitForResponse(r=>new URL(r.url()).pathname==="/engine/plugins/manucraft@dev/api/chapter",{timeout:15000});
      await page.locator('[data-chapter-id="'+chapterId+'"]').click();
      assert.equal((await read).status(),200,"Private chapter read status");
      await page.locator(".mc-book-page").waitFor();
    }
    await page.screenshot({path:path.join(screenshots,"private-preview.png")});
    assert.equal(recordedCandidateInputs().length,0,"Private preview must make no agent inputs");
    console.log("Read-only private preview rendered; screenshot stays in local fixture directory.");
  } finally { await context.close(); }
}

async function assertReadingLayout(page, mobile) {
  if(process.env.MANUCRAFT_CONTAINER_LAYOUT_PROOF!=="1") return;
  const widths=await page.evaluate(()=>{
    const rect=sel=>document.querySelector(sel).getBoundingClientRect();
    const css=sel=>getComputedStyle(document.querySelector(sel));
    const title=document.querySelector(".mc-book-title");
    return {
      container:Math.round(rect(".mc-app").width),
      sidebar:Math.round(rect(".mc-sidebar").width),
      paper:Math.round(rect(".mc-book-page").width),
      text:Math.round(rect(".mc-source-text").width),
      reviewBelow:rect(".mc-review").top>=rect(".mc-book-page").bottom+8,
      paperBottom:Math.round(rect(".mc-book-page").bottom),
      reviewTop:Math.round(rect(".mc-review").top),
      titleFits:title.scrollWidth<=title.clientWidth+1,
      columns:css(".mc-columns").gridTemplateColumns.split(" ").length
    };
  });
  console.log("Container-aware reading layout",mobile?"mobile":"desktop",JSON.stringify(widths));
  assert.equal(widths.columns,mobile?1:2);
  assert.ok(widths.reviewBelow,"Review rail must move under the reading surface");
  assert.ok(widths.titleFits,"Long structural label must wrap within the book sheet");
  assert.ok(widths.paper>=(mobile?275:540),"Book paper must retain a readable surface width");
  assert.ok(widths.text>=(mobile?235:420),"Body-text width must be readable");
  const h=page.locator(".mc-book-title");
  assert.ok(!(await h.textContent()).includes("(chapter mapping unconfirmed)"));
  await page.locator(".mc-book-mapping").getByText("Chapter mapping unconfirmed",{exact:true}).waitFor();
  assert.ok((await page.locator('[data-chapter-id="chapter-01"]').getAttribute("aria-label")).includes("(chapter mapping unconfirmed)"));
}

async function generatedRenderFlow() {
  const receipt=JSON.parse(readFileSync(path.join(realEngineFixture,"generated-receipt.json"),"utf8"));
  const {context,page}=await openApp(1440,900,{record:true});
  try {
    await page.getByRole("button",{name:"Local Coder",exact:true}).first().click();
    const panel=page.getByRole("complementary",{name:"Session Controls"});
    const menu=panel.getByRole("button",{name:receipt.name,exact:true});
    await menu.waitFor({timeout:10000});
    await menu.click();
    await page.getByRole("heading",{name:receipt.name,exact:true}).waitFor({timeout:15000});
    await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).waitFor({timeout:10000});
    const pages=page.getByRole("navigation",{name:"Workspace pages"});
    await pages.getByRole("button",{name:"Overview",exact:true}).click();
    await page.getByRole("heading",{name:"Project map",exact:true}).waitFor();
    assert.equal(await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).count(),0);
    assert.equal(await page.locator(".kr-grid-triad").count(),1);
    if(screenshots) await page.screenshot({path:path.join(screenshots,"multipage-overview.png")});
    await pages.getByRole("button",{name:"Page 2",exact:true}).click();
    await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).waitFor();
    assert.equal(await page.getByRole("heading",{name:"Project map",exact:true}).count(),0);
    assert.equal(await page.locator("[data-plugin='json-render-workspace'].kr-theme-orchid").count(),1);
    assert.equal(await page.locator(".kr-grid-focus").count(),1);
    const tasks=page.getByRole("region",{name:"Panel task definitions"});
    await tasks.getByText("Notes · Visible",{exact:true}).click();
    assert.equal(await tasks.getByRole("textbox",{name:"Notes instructions"}).inputValue(),"Use synthetic totals in the panel.");
    await tasks.getByRole("button",{name:"Hide Notes"}).click();
    await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).waitFor({state:"hidden"});
    await tasks.getByRole("button",{name:"Restore Notes"}).click();
    await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).waitFor();
    await tasks.getByText("Metrics · Archived",{exact:true}).click();
    await tasks.getByRole("button",{name:"Restore Metrics"}).click();
    await page.getByRole("heading",{name:"Metrics",exact:true}).waitFor();
    await tasks.getByRole("button",{name:"Archive Metrics"}).click();
    await page.getByRole("heading",{name:"Metrics",exact:true}).waitFor({state:"hidden"});
    await tasks.getByText("Metrics · Archived",{exact:true}).waitFor();
    if(screenshots) await page.screenshot({path:path.join(screenshots,"multipage-panel-metadata.png")});
    if(screenshots) await page.screenshot({path:path.join(screenshots,"generated-independent-plugin.png")});
    console.log("Independent persistent generated plugin rendered through actual scratch host asset and engine routes.");
    const data=path.join(realEngineFixture,"home/.kollab/plugin-data",receipt.id+"@dev");
    const file=path.join(data,"layout-state.json");
    const save=page.getByRole("button",{name:"Save layout to disk"});
    assert.ok(!existsSync(file));
    await save.click();
    await page.getByText("Saved JSON is current.",{exact:true}).waitFor();
    const initial=JSON.parse(readFileSync(file,"utf8"));
    assert.equal(initial.pages.length,2);
    const selectPage=doc=>doc.pages.find(page=>page.id===doc.activePageId);
    assert.equal(selectPage(initial).layout.elements.topbar.props.title,receipt.name);
    assert.deepEqual(selectPage(initial).panels.find(panel=>panel.title==="Notes").output,{summary:"Synthetic native result: prioritize synthetic totals."});
    assert.ok(selectPage(initial).panels.find(panel=>panel.title==="Metrics").softDeleted);
    assert.ok(initial.pages.find(page=>page.id==="project-overview").panels.every(panel=>panel.output===null));
    function externalWrite(raw) {
      assert.ok(realEngineFixture.startsWith("/tmp/creator-multipage-proof."));
      execFileSync(process.env.CREATOR_FIXTURE_PYTHON,["-c",`
import os,sys,tempfile
from pathlib import Path
from kollabor_config.file_lock import locked_file
root=Path(sys.argv[1]); assert root.is_relative_to(Path.home())
locks=root/"locks";locks.mkdir(exist_ok=True)
with locked_file(locks/"layout-state.lock",private=True):
    fd,path=tempfile.mkstemp(dir=root,prefix=".external-synthetic-")
    with os.fdopen(fd,"wb") as stream:
        stream.write(sys.argv[2].encode());stream.flush();os.fsync(stream.fileno())
    os.replace(path,root/"layout-state.json")
`,data,raw],{stdio:"inherit"});
    }
    const external=structuredClone(initial);
    selectPage(external).layout.elements.topbar.props.title="Synthetic external edit";
    externalWrite(JSON.stringify(external));
    await page.getByRole("heading",{name:"Synthetic external edit",exact:true}).waitFor({timeout:10000});
    if(screenshots) await page.screenshot({path:path.join(screenshots,"persistent-external-edit.png")});
    externalWrite("{");
    await page.getByText("JSON on disk is invalid or unavailable. Last valid view retained.",{exact:true}).waitFor();
    await page.getByRole("heading",{name:"Synthetic external edit",exact:true}).waitFor();
    if(screenshots) await page.screenshot({path:path.join(screenshots,"persistent-partial-retained.png")});
    selectPage(external).layout.elements.topbar.props.title="Recovered valid JSON";
    externalWrite(JSON.stringify(external));
    await page.getByRole("heading",{name:"Recovered valid JSON",exact:true}).waitFor();
    await page.getByText("JSON layout editor",{exact:true}).click();
    const editor=page.getByRole("textbox",{name:"Layout JSON",exact:true});
    const local=JSON.parse(await editor.inputValue());
    selectPage(local).layout.elements.topbar.props.title="Saved edited UI JSON";
    // Explicit user-entered inert output on the other page, never fabricated as
    // another model result. The genuine synthetic builder output stays intact.
    const firstPage=local.pages.find(page=>page.id==="project-overview");
    const firstPanel=firstPage.panels.find(panel=>panel.id==="project-map");
    firstPanel.output={summary:"User-entered first-page output"};
    firstPage.layout.elements[firstPanel.elementId].props.body="User-entered first-page output";
    await editor.fill(JSON.stringify(local,null,2));
    await page.getByRole("button",{name:"Apply validated JSON to preview"}).click();
    await save.click();
    await page.getByText("Saved JSON is current.",{exact:true}).waitFor();
    const saved=JSON.parse(readFileSync(file,"utf8"));
    assert.equal(selectPage(saved).layout.elements.topbar.props.title,"Saved edited UI JSON");
    assert.deepEqual(saved.pages.find(page=>page.id==="project-overview").panels.find(panel=>panel.id==="project-map").output,{summary:"User-entered first-page output"});
    assert.deepEqual(selectPage(saved).panels.find(panel=>panel.title==="Notes").output,{summary:"Synthetic native result: prioritize synthetic totals."});
    if(screenshots) await page.screenshot({path:path.join(screenshots,"persistent-ui-save.png")});
    const staleRevision=sha256(readFileSync(file),"hex");
    const draft=structuredClone(saved);selectPage(draft).layout.elements.topbar.props.title="Unsaved local draft";
    await editor.fill(JSON.stringify(draft));
    await page.getByRole("button",{name:"Apply validated JSON to preview"}).click();
    const concurrent=structuredClone(saved);selectPage(concurrent).layout.elements.topbar.props.title="Newer external edit";
    externalWrite(JSON.stringify(concurrent));
    await page.getByText("JSON changed on disk. Reload before saving; your unsaved draft is preserved.",{exact:true}).waitFor();
    assert.ok(await save.isDisabled());
    assert.equal(selectPage(JSON.parse(await editor.inputValue())).layout.elements.topbar.props.title,"Unsaved local draft");
    const stale=await page.request.put(origin+`/engine/plugins/${receipt.id}@dev/api/layout-state`,{data:{expectedRevision:staleRevision,layout:draft}});
    assert.equal(stale.status(),409);
    assert.equal(selectPage(JSON.parse(readFileSync(file,"utf8"))).layout.elements.topbar.props.title,"Newer external edit");
    if(screenshots) {
      await page.screenshot({path:path.join(screenshots,"persistent-conflict.png")});
      await page.getByRole("region",{name:"Layout file status"}).scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(screenshots,"persistent-conflict-status.png")});
    }
    page.once("dialog",dialog=>dialog.accept());
    await page.getByRole("button",{name:"Reload from disk"}).click();
    await page.getByRole("heading",{name:"Newer external edit",exact:true}).waitFor();
    if(screenshots) await page.screenshot({path:path.join(screenshots,"persistent-reload.png")});
    console.log("Multi-page actual host proof: independent page navigation/output, archive/hide/restore; cooperative external disk edit→UI, partial retains last valid, explicit UI save→same JSON, concurrent conflict preserved draft, direct stale CAS refused and reload latest, no rebuild.");
  } catch(e) { if(screenshots) await page.screenshot({path:path.join(screenshots,"generated-render-debug.png")}); console.log("DEBUG",await page.locator("body").innerText()); throw e; }
  finally {const video=page.video();await context.close();if(video)await video.saveAs(path.join(realEngineFixture,"videos","generated-multipage.webm"));}
}

async function creatorJointFlow() {
  const {context,page}=await openApp(1440,900,{record:true});
  try {
    await page.getByRole("button",{name:"Local Coder",exact:true}).first().click({timeout:10000});
    const panel=page.getByRole("complementary",{name:"Session Controls"});
    await panel.waitFor({timeout:10000});
    await panel.getByRole("button",{name:"ManuCraft",exact:true}).first().waitFor({timeout:10000});
    assert.equal(await panel.getByRole("button",{name:"Create Plugin",exact:true}).count(),0);
    await panel.getByRole("button",{name:"Settings",exact:true}).first().click();
    const settings=page.getByRole("dialog",{name:"Settings"});
    await settings.getByRole("button",{name:"Plugins",exact:true}).click();
    await settings.getByRole("button",{name:/Create Plugin/}).first().click();
    const toggle=settings.getByRole("switch",{name:"Create Plugin enabled"});
    await toggle.click();
    const review=page.getByRole("dialog",{name:"Enable Create Plugin?"});
    await review.waitFor();
    assert.match(await review.innerText(),/only when you ask for one/);
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-bundled-review.png")});
    await review.getByRole("button",{name:"Cancel",exact:true}).click();
    assert.equal(await toggle.getAttribute("aria-checked"),"false");
    await toggle.click();
    await review.waitFor();
    const approved=page.waitForResponse(r=>new URL(r.url()).pathname==="/engine/plugins/create-plugin/builtin-review"&&r.request().method()==="POST");
    await review.getByRole("button",{name:"Approve and Enable",exact:true}).click();
    assert.equal((await approved).status(),200);
    await page.keyboard.press("Escape");
    await settings.waitFor({state:"hidden",timeout:10000});
    const creator=panel.getByRole("button",{name:"Create Plugin",exact:true}).first();
    const manu=panel.getByRole("button",{name:"ManuCraft",exact:true}).last();
    await creator.waitFor({timeout:10000});
    assert.ok((await creator.boundingBox()).y < (await manu.boundingBox()).y);
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-bundled-menu.png")});
    await panel.getByRole("button",{name:"Create Plugin",exact:true}).first().click();
    await page.getByRole("heading",{name:"Create Plugin",exact:true}).first().waitFor({timeout:10000});
    await page.waitForTimeout(500);
    if(await page.getByRole("button",{name:"View Error",exact:true}).count()) {await page.getByRole("button",{name:"View Error",exact:true}).click(); console.log("PLUGIN ERROR",await page.locator("body").innerText()); throw Error("Creator failed to render");}
    await page.getByRole("button",{name:"Choose template Project Hub",exact:true}).click({timeout:8000});
    await page.getByRole("button",{name:"Choose palette Rosewood",exact:true}).click();
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-gallery-template.png")});
    await page.waitForTimeout(700);
    await page.getByRole("button",{name:"Add page",exact:true}).click();
    await page.getByRole("tab",{name:"Page 2",exact:true}).waitFor();
    await page.getByRole("button",{name:"Add Metrics panel",exact:true}).click();
    await page.getByRole("button",{name:"Archive selected panel",exact:true}).click();
    await page.getByRole("button",{name:"Add Notes panel",exact:true}).click();
    await page.getByRole("button",{name:"Focus",exact:true}).click();
    await page.locator("#panel-instruction").fill("Use synthetic totals in the panel.");
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-gallery-wizard.png")});
    const start=page.waitForResponse(r=>new URL(r.url()).pathname==="/engine/plugins/create-plugin/api/runs"&&r.request().method()==="POST",{timeout:15000});
    await page.getByRole("button",{name:"Ask builder",exact:true}).click();
    const started=await start;
    assert.equal(started.status(),200,await started.text());
    const initial=await started.json();
    await page.getByText("Synthetic fixture: What should this panel prioritize?",{exact:true}).waitFor({timeout:30000});
    await page.getByText("Waiting for your answer",{exact:true}).waitFor({timeout:5000});
    assert.equal(await page.locator(".brand-overline").innerText(),"KOLLAB · PLUGIN STUDIO");
    await page.waitForTimeout(900);
    await page.locator("#builder-answer").fill("Prioritize synthetic totals.");
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-native-question.png")});
    const answer=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith("/answer")&&r.request().method()==="POST",{timeout:10000});
    await page.getByRole("button",{name:"Send answer to builder",exact:true}).click();
    const response=await answer; assert.equal(response.status(),200,await response.text());
    const receipt=await response.json();
    assert.equal(receipt.sessionId,initial.sessionId);
    assert.equal(receipt.previousAgentRunId,initial.agentRunId);
    assert.notEqual(receipt.agentRunId,initial.agentRunId);
    await page.getByText("Synthetic native result: prioritize synthetic totals.",{exact:true}).waitFor({timeout:30000});
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-native-result.png")});
    const turns=readFileSync(path.join(realEngineFixture,"creator-turns.jsonl"),"utf8").trim().split("\n").map(JSON.parse);
    assert.equal(turns.length,2);
    assert.equal(turns[0].pid,turns[1].pid); assert.equal(turns[0].session,turns[1].session);
    assert.equal(turns[0].request_id,initial.agentRunId); assert.equal(turns[1].request_id,receipt.agentRunId);
    console.log("Creator real browser+engine+actual native broker synthetic proof: two turns, same real child PID/session, distinct correlated result IDs.");
    await page.waitForTimeout(900);
    await page.getByRole("button",{name:"Apply suggestion to preview",exact:true}).click();
    const exportSection=page.getByRole("region",{name:"Generate plugin"});
    await exportSection.getByLabel("New plugin name").fill("Synthetic Project Hub");
    await exportSection.getByRole("button",{name:"Review generated plugin"}).click();
    const reviewExport=exportSection.getByRole("group",{name:"Review generation"});
    await reviewExport.waitFor();
    assert.match(await reviewExport.innerText(),/All pages and archived panels are preserved/);
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-generate-review.png")});
    await reviewExport.getByRole("button",{name:"Cancel",exact:true}).click();
    assert.ok(!existsSync(path.join(realEngineFixture,"home/.kollab/plugin-data/create-plugin/generated-plugins")));
    await exportSection.getByRole("button",{name:"Review generated plugin"}).click();
    await reviewExport.waitFor();
    const generated=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith("/generate")&&r.request().method()==="POST");
    await reviewExport.getByRole("button",{name:"Generate plugin",exact:true}).click();
    const exported=await generated;
    assert.equal(exported.status(),200,await exported.text());
    const candidateReceipt=await exported.json();
    assert.equal(candidateReceipt.installed,false);
    assert.match(candidateReceipt.id,/^generated-[a-f0-9]{24}$/);
    assert.equal(candidateReceipt.name,"Synthetic Project Hub");
    await exportSection.getByText("Plugin candidate generated · not installed", {exact:true}).waitFor();
    const candidateRoot=path.resolve(candidateReceipt.path);
    assert.equal(path.dirname(candidateRoot),path.join(realEngineFixture,"home/.kollab/plugin-data/create-plugin/generated-plugins").replace(/^\/tmp\//,"/private/tmp/"));
    const manifest=JSON.parse(readFileSync(path.join(candidateRoot,"kollab-plugin.json"),"utf8"));
    assert.equal(manifest.id,candidateReceipt.id);
    assert.deepEqual(manifest.uses,[]);
    assert.ok(!manifest.builtin&&manifest.engine==="python/layout_engine.py:make_router");
    const layout=JSON.parse(readFileSync(path.join(candidateRoot,"web/dist/layout.json"),"utf8"));
    assert.equal(layout.pages.length,2);
    assert.equal(layout.activePageId,"custom-page-1");
    assert.equal(layout.pages[0].layout.elements.workspace.props.theme,"orchid");
    assert.equal(layout.pages[0].layout.elements.columns.props.grid,"triad");
    const second=layout.pages[1];assert.equal(second.layout.elements.columns.props.grid,"focus");
    assert.ok(second.panels.some(panel=>panel.output?.summary==="Synthetic native result: prioritize synthetic totals."));
    assert.ok(second.panels.some(panel=>panel.title==="Metrics"&&panel.softDeleted));
    assert.ok(layout.pages[0].panels.every(panel=>panel.output===null));
    writeFileSync(path.join(realEngineFixture,"generated-receipt.json"),JSON.stringify(candidateReceipt,null,2));
    if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-generated-receipt.png")});
    console.log("Creator generation: cancel created no directory; explicit confirmed output contains the reviewed synthetic result and selected palette, not installed.");
  } catch(e){ if(screenshots) await page.screenshot({path:path.join(screenshots,"creator-debug.png")}); console.log("DEBUG",await page.locator("body").innerText()); throw e; }
  finally { const video=page.video();await context.close();if(video)await video.saveAs(path.join(realEngineFixture,"videos","creator-wizard.webm")); }
  await manucraftWorkspaceFlow();
}

async function manucraftWorkspaceFlow() {
  const readResponse=(page,route)=>page.waitForResponse(r=>new URL(r.url()).pathname === "/engine/plugins/manucraft@dev/api/"+route,{timeout:10000});
  async function openPlugin(page,mobile) {
    const panel = mobile ? page.getByRole("dialog",{name:"Session Controls"}) : page.getByRole("complementary",{name:"Session Controls"});
    if (mobile) await page.getByRole("button",{name:"Session Controls",exact:true}).click({timeout:10000});
    await panel.waitFor({timeout:10000});
    const pending=readResponse(page,"workspace");
    if (mobile) await panel.getByRole("button",{name:"ManuCraft",exact:true}).first().click({timeout:10000});
    else await clickPluginControl(page,panel.getByRole("button",{name:"ManuCraft",exact:true}).first(),"ManuCraft view");
    const response=await pending;
    assert.equal(response.status(),200,await response.text());
  }
  async function openChapter(page,book,i) {
    const requested=readResponse(page,"chapter");
    await page.locator('[data-chapter-id="chapter-0'+i+'"]').click();
    const response = await requested;
    assert.equal(response.status(),200,await response.text());
    await page.getByText("Synthetic Fixture Book "+book+", paragraph "+i+".",{exact:true}).waitFor({timeout:10000});
  }
  const {context,page}=await openApp(1440,900);
  try {
    await page.getByRole("button",{name:"Local Coder",exact:true}).first().click({timeout:10000});
    await openPlugin(page,false);
    await page.getByRole("heading",{name:"Fixture Book A",exact:true}).waitFor({timeout:10000});
    await openChapter(page,"A",1);
    await assertReadingLayout(page,false);
    await page.waitForTimeout(800);
    if(screenshots&&process.env.MANUCRAFT_CONTAINER_LAYOUT_PROOF==="1") await page.screenshot({path:path.join(screenshots,"manucraft-real-engine-desktop-long-title.png")});
    await openChapter(page,"A",2);
    await assertReadingLayout(page,false);
    if(screenshots) await page.screenshot({path:path.join(screenshots,"manucraft-real-engine-desktop.png")});
    const refresh=readResponse(page,"workspace");
    await page.getByRole("button",{name:"Refresh workspace metadata",exact:true}).click();
    assert.equal((await refresh).status(),200);
    await page.getByRole("heading",{name:"Choose a chapter",exact:true}).waitFor();
    await openChapter(page,"A",1);
    console.log("Actual ManuCraft: fixture Book A chapters 1 and 2 and refresh passed.");
    await page.getByRole("button",{name:"Open Settings",exact:true}).click();
    await page.getByRole("button",{name:"Start fresh",exact:true}).click();
    let pending=page.waitForEvent("dialog",{timeout:5000});
    let click=page.getByRole("button",{name:"Review and send setup",exact:true}).click();
    let dialog=await pending;
    assert.match(dialog.message(),/ManuCraft[\s\S]*workspace[\s\S]*Start fresh[\s\S]*Do not change the manuscript/i);
    await dialog.dismiss(); await click;
    await page.getByText("Setup request was cancelled. No message was sent.",{exact:true}).waitFor();
    assert.equal(recordedCandidateInputs().length,0);
    pending=page.waitForEvent("dialog",{timeout:5000});
    const posted=page.waitForResponse(resp=>new URL(resp.url()).pathname==="/engine/sessions/fixture-session/inputs"&&resp.request().method()==="POST");
    click=page.getByRole("button",{name:"Review and send setup",exact:true}).click();
    dialog=await pending; await dialog.accept(); await click;
    assert.equal((await posted).status(),202);
    const captured=recordedCandidateInputs();
    assert.equal(captured.length,1);
    assert.equal(captured[0].session,"fixture-session");
    assert.match(captured[0].params.text,/Do not change the manuscript/i);
    console.log("Actual ManuCraft: decline zero sends, approval exactly one fixture RPC record.");
    const other=page.getByRole("button",{name:"Local Coder B",exact:true}).first();
    await other.click({timeout:10000});
    await openPlugin(page,false);
    await page.getByRole("heading",{name:"Fixture Book B",exact:true}).waitFor({timeout:10000});
    await openChapter(page,"B",1);
    assert.equal(await page.getByText("Synthetic Fixture Book A, paragraph 1.",{exact:true}).count(),0);
    console.log("Actual ManuCraft: selected second session shows only Book B.");
  } catch(e) {
    if(screenshots) await page.screenshot({path:path.join(screenshots,"desktop-debug.png")});
    console.log("DEBUG",await page.locator("body").innerText()); throw e;
  } finally { await context.close(); }
  sessions.sessions.splice(1,1);
  const mobile=await openApp(390,844,{touch:true});
  try {
    await openPlugin(mobile.page,true);
    await mobile.page.getByRole("heading",{name:"Fixture Book A",exact:true}).waitFor({timeout:10000});
    await openChapter(mobile.page,"A",1);
    await assertReadingLayout(mobile.page,true);
    await assertFits(mobile.page,"390px ManuCraft actual read");
    if(screenshots) await mobile.page.screenshot({path:path.join(screenshots,"manucraft-real-engine-mobile.png")});
  } catch(e){ if(screenshots) await mobile.page.screenshot({path:path.join(screenshots,"mobile-debug.png")}); console.log("MOBILE DEBUG",await mobile.page.locator("body").innerText()); throw e; } finally { await mobile.context.close(); }
}

async function manucraftHandoffFlow() {
  const { context, page } = await openApp(1440, 900);
  try {
    const panel = page.getByRole("complementary", {name:"Session Controls"});
    await panel.waitFor({timeout:10000});
    await clickPluginControl(page, panel.getByRole("button", {name:"ManuCraft", exact:true}).first(), "ManuCraft view");
    // Menu and view share the same name; choose session view if the global page opens first.
    const start = page.getByRole("button",{name:"Start fresh",exact:true});
    await start.waitFor({timeout:10000});
    const initial = page.waitForEvent("dialog", {timeout:5000});
    const firstClick = start.click();
    const declined = await initial;
    assert.match(declined.message(), /ManuCraft.*\/fixture[\s\S]*Start fresh[\s\S]*Do not change the manuscript/);
    await declined.dismiss();
    await firstClick;
    await page.getByText("Cancelled. Nothing was sent.",{exact:true}).waitFor();
    assert.equal(recordedCandidateInputs().length,0);
    const next = page.waitForEvent("dialog",{timeout:5000});
    const admitted = page.waitForResponse(resp => new URL(resp.url()).pathname === "/engine/sessions/fixture-session/inputs" && resp.request().method() === "POST", {timeout:5000});
    const secondClick = page.getByRole("button",{name:"Review and send setup",exact:true}).click();
    const approved = await next;
    await approved.accept();
    await secondClick;
    await admitted;
    const captured = recordedCandidateInputs();
    assert.equal(captured.length,1);
    if (realEngineFixture) {
      assert.equal(captured[0].session,"fixture-session");
      assert.equal(captured[0].method,"state.chat_stream.add_input");
    }
    assert.match((realEngineFixture ? captured[0].params : captured[0]).text, /Start fresh.*\/fixture.*Do not change the manuscript/);
    console.log(`ManuCraft browser proof: real built host and candidate, refusal sends zero, approval posts exactly one fixture input${realEngineFixture ? " through real authenticated engine and isolated RPC recorder" : ""}`);
  } finally { await context.close(); }
}

async function desktopFlow() {
  const { context, page } = await openApp(1440, 900);
  try {
    const panel = page.getByRole("complementary", { name: "Session Controls" });
    await panel.waitFor({ timeout: 10000 });
    await showHelloView(page, panel);
    await assertFits(page, "1440px hello view");
    await screenshot(page, 1440);
    await clickPluginControl(page, page.getByRole("button", { name: "Say Hello", exact: true }), "Say Hello");
    await page.getByText("Hello count: 1", { exact: true }).waitFor({ timeout: 5000 });
    await clickPluginControl(page, page.getByRole("button", { name: "Open Hello Dialog", exact: true }), "Open Hello Dialog");
    const dialog = page.getByRole("dialog", { name: "Hello Dialog", exact: true });
    await dialog.getByText("Hello from the dialog.", { exact: true }).waitFor({ timeout: 5000 });
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden", timeout: 5000 });
    await clickPluginControl(page, panel.getByRole("button", { name: "Hello Page", exact: true }), "Hello Page");
    await page.getByRole("heading", { name: "Hello Page", exact: true }).waitFor({ timeout: 5000 });
    await page.getByText("This page is provided by the Hello plugin.", { exact: true }).waitFor({ timeout: 5000 });
    await assertFits(page, "1440px hello page");
    await clickPluginControl(page, page.getByRole("button", { name: "Close Hello Page", exact: true }), "Close Hello Page");
  } finally {
    await context.close();
  }
}

// Below 1024 px the session panel is a sheet opened from the header button, not a side column.
async function tabletFlow() {
  const { context, page } = await openApp(820, 1000);
  try {
    await page.getByRole("button", { name: "Session Controls", exact: true }).click({ timeout: 10000 });
    const sheet = page.getByRole("dialog", { name: "Session Controls", exact: true });
    await sheet.waitFor({ timeout: 5000 });
    await sheet.getByRole("button", { name: "Hello View", exact: true }).click({ timeout: 5000 });
    await sheet.waitFor({ state: "hidden", timeout: 5000 });
    await page.getByText("Hello from your plugin!", { exact: true }).waitFor({ timeout: 5000 });
    await assertFits(page, "820px hello view");
    await screenshot(page, 820);
  } finally {
    await context.close();
  }
}

async function phoneFlow() {
  const { context, page } = await openApp(390, 844, { touch: true });
  try {
    const coarse = await page.evaluate(() => matchMedia("(pointer: coarse)").matches);
    assert.ok(coarse, "touch emulation reports a coarse pointer");
    await page.getByRole("button", { name: "Session Controls", exact: true }).click({ timeout: 10000 });
    const sheet = page.getByRole("dialog", { name: "Session Controls", exact: true });
    await sheet.waitFor({ timeout: 5000 });
    await assertTouchTarget(sheet.getByRole("button", { name: "Hello View", exact: true }), "Hello View row");
    await assertTouchTarget(sheet.getByRole("button", { name: "Hello Page", exact: true }), "Hello Page row");
    await sheet.getByRole("button", { name: "Hello View", exact: true }).click({ timeout: 5000 });
    await sheet.waitFor({ state: "hidden", timeout: 5000 });
    await page.getByText("Hello from your plugin!", { exact: true }).waitFor({ timeout: 5000 });
    await assertFits(page, "390px hello view");
    await screenshot(page, 390);
    await page.getByRole("button", { name: "Open Hello Dialog", exact: true }).click({ timeout: 5000 });
    const dialog = page.getByRole("dialog", { name: "Hello Dialog", exact: true });
    await dialog.waitFor({ timeout: 5000 });
    // Needs #1397 (44px dialog and sheet close buttons). Re-add
    // assertTouchTarget(dialog.getByRole("button", { name: "Close", exact: true }), "Hello Dialog close") once #1397 is merged.
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden", timeout: 5000 });
    await page.getByRole("button", { name: "Session Controls", exact: true }).click({ timeout: 5000 });
    await sheet.waitFor({ timeout: 5000 });
    await sheet.getByRole("button", { name: "Hello Page", exact: true }).click({ timeout: 5000 });
    await page.getByRole("heading", { name: "Hello Page", exact: true }).waitFor({ timeout: 5000 });
    await assertFits(page, "390px hello page");
    await page.getByRole("button", { name: "Close Hello Page", exact: true }).click({ timeout: 5000 });
  } finally {
    await context.close();
  }
}

async function livePluginRemovalFlow() {
  setPluginEntries([plugin]);
  const { context, page } = await openApp(1440, 900);
  try {
    const panel = page.getByRole("complementary", { name: "Session Controls" });
    await panel.waitFor({ timeout: 10000 });
    const helloViewTab = panel.getByRole("button", { name: "Hello View", exact: true });
    await helloViewTab.waitFor({ timeout: 10000 });
    await page.evaluate(() => {
      window.__pluginsLiveRemovalMarker = "still here";
    });

    await showHelloView(page, panel);
    await clickPluginControl(page, page.getByRole("button", { name: "Open Hello Dialog", exact: true }), "Open Hello Dialog");
    const dialog = page.getByRole("dialog", { name: "Hello Dialog", exact: true });
    await dialog.waitFor({ timeout: 5000 });

    const originalUrl = page.url();
    setPluginEntries([]);
    await dialog.waitFor({ state: "hidden", timeout: 5000 });
    await helloViewTab.waitFor({ state: "hidden", timeout: 5000 });
    await panel.getByRole("button", { name: "Hello Page", exact: true }).waitFor({ state: "hidden", timeout: 5000 });
    const chatTab = panel.getByRole("button", { name: "Chat", exact: true });
    await chatTab.waitFor({ timeout: 5000 });
    await page.waitForFunction((button) => button?.getAttribute("aria-pressed") === "true", await chatTab.elementHandle());
    assert.equal(await chatTab.getAttribute("aria-pressed"), "true", "removing Hello returns its active view tab to Chat");
    assert.equal(await page.evaluate(() => window.__pluginsLiveRemovalMarker), "still here", "Hello is removed without reloading the page");
    assert.equal(page.url(), originalUrl, "removing Hello keeps the current URL");

    setPluginEntries([plugin]);
    await helloViewTab.waitFor({ timeout: 5000 });
    const helloPageRow = panel.getByRole("button", { name: "Hello Page", exact: true });
    await helloPageRow.waitFor({ timeout: 5000 });
    await clickPluginControl(page, helloPageRow, "Hello Page");
    await page.getByRole("heading", { name: "Hello Page", exact: true }).waitFor({ timeout: 5000 });
    await page.getByText("This page is provided by the Hello plugin.", { exact: true }).waitFor({ timeout: 5000 });
    const helloPageTab = page.getByRole("tab", { name: "Hello", exact: true });
    await helloPageTab.waitFor({ timeout: 5000 });

    const pageUrl = page.url();
    setPluginEntries([]);
    await page.getByText("Hello is off", { exact: true }).waitFor({ timeout: 5000 });
    await page.getByRole("button", { name: "Back to Chat", exact: true }).waitFor({ timeout: 5000 });
    await helloPageTab.waitFor({ state: "hidden", timeout: 5000 });
    assert.equal(
      await page.getByText("This page is provided by the Hello plugin.", { exact: true }).count(),
      0,
      "removing Hello drops its page content",
    );
    assert.equal(await page.evaluate(() => window.__pluginsLiveRemovalMarker), "still here", "the open Hello page is updated without reloading");
    assert.equal(page.url(), pageUrl, "removing Hello keeps the open page URL");
  } finally {
    await context.close();
    setPluginEntries([plugin]);
  }
}

async function throwingBundleFlow() {
  setPluginEntries([plugin, brokenPlugin]);
  const { context, page } = await openApp(1440, 900);
  try {
    const panel = page.getByRole("complementary", { name: "Session Controls" });
    await panel.waitFor({ timeout: 10000 });
    const brokenRow = panel.getByRole("button", { name: /Broken Plugin/ });
    await brokenRow.getByText("Failed to Load", { exact: true }).waitFor({ timeout: 10000 });
    await showHelloView(page, panel);
    await clickPluginControl(page, page.getByRole("button", { name: "Say Hello", exact: true }), "Say Hello");
    await page.getByText("Hello count: 1", { exact: true }).waitFor({ timeout: 5000 });
  } finally {
    await context.close();
    setPluginEntries([plugin]);
  }
}

async function pluginsOffFlow() {
  pluginListRequests = 0;
  pluginLoadRequests = 0;
  const { context, page } = await openApp(1440, 900, { route: "/?plugins=off" });
  try {
    await page.getByRole("complementary", { name: "Session Controls" }).waitFor({ timeout: 10000 });
    await page.waitForTimeout(1000);
    assert.equal(pluginListRequests, 0, "?plugins=off requests no plugin list");
    assert.equal(pluginLoadRequests, 0, "?plugins=off loads no plugin code or event stream");
    assert.equal(
      await page.getByRole("button", { name: "Hello View", exact: true }).count(),
      0,
      "?plugins=off shows no Hello View",
    );
  } finally {
    await context.close();
  }
}

async function pluginCssWarningFlow() {
  const { context, page } = await openApp(1440, 900);
  try {
    await page.getByRole("button", { name: "Settings" }).first().click();
    const settings = page.getByRole("dialog", { name: "Settings" });
    await settings.getByRole("button", { name: "Plugins", exact: true }).click();
    const add = settings.getByRole("button", { name: "Add Plugin", exact: true });
    await add.waitFor({ state: "visible", timeout: 5000 });
    await add.click();
    const review = page.getByRole("dialog", { name: "Add Plugin" });
    await review.getByLabel("Git URL").fill("https://example.invalid/plugin");
    await review.getByRole("button", { name: "Review", exact: true }).click();
    await review.getByRole("alert").filter({ hasText: cssWarning }).waitFor({ timeout: 5000 });
    if (screenshots) {
      mkdirSync(screenshots, { recursive: true });
      await page.screenshot({ path: path.join(screenshots, "plugin-css-warning.png") });
    }
  } finally {
    await context.close();
  }
}

async function chapterReviewFlow(){
  const {context,page}=await openApp(1440,900);const count=()=>existsSync(path.join(realEngineFixture,"native-turns.jsonl"))?readFileSync(path.join(realEngineFixture,"native-turns.jsonl"),"utf8").trim().split("\n").length:0;
  const choose=async(label,title)=>{await page.getByRole("button",{name:label,exact:true}).first().click({timeout:10000});const panel=page.getByRole("complementary",{name:"Session Controls"});await panel.waitFor();const refreshed=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/api/workspace'),{timeout:10000});await panel.getByRole("button",{name:"ManuCraft",exact:true}).first().click();assert.equal((await refreshed).status(),200);await page.getByRole("heading",{name:title,exact:true}).waitFor();await page.waitForTimeout(200);const chapter=page.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/api/chapter'),{timeout:10000});await page.locator('[data-chapter-id="chapter-01"]').click({timeout:10000});assert.equal((await chapter).status(),200);};
  try{
    await choose("Local Coder","Example Book");await page.getByText("Mara enters the orchard. Leon hands Mara a map. Mara follows the path.",{exact:true}).waitFor({timeout:10000});await page.locator('[data-panel-id="sequence"]').click();const field=page.getByRole("textbox",{name:"Review native API loadout"});await field.fill("synthetic-panel-profile");const before=count();
    let waiting=page.waitForEvent("dialog");let clicking=page.getByRole("button",{name:"Update Sequence & characters"}).click();let dialog=await waiting;assert.match(dialog.message(),/selected, verified chapter[\s\S]*synthetic-panel-profile/);await dialog.dismiss();await clicking;await page.waitForTimeout(500);assert.equal(count(),before,"declining host confirmation starts no agent");
    waiting=page.waitForEvent("dialog");clicking=page.getByRole("button",{name:"Update Sequence & characters"}).click();dialog=await waiting;await dialog.accept();await clicking;await page.getByText("What milestone should this panel prioritize?",{exact:true}).waitFor({timeout:30000});if(screenshots)await page.screenshot({path:path.join(screenshots,"manucraft-chapter-diagram-question.png"),fullPage:true});
    await page.getByRole("textbox",{name:"Review answer"}).fill("Synthetic validation only");waiting=page.waitForEvent("dialog");clicking=page.getByRole("button",{name:"Send answer"}).click();dialog=await waiting;await dialog.accept();await clicking;await page.getByText("Proposed review · not yet saved",{exact:true}).waitFor({timeout:30000});assert.equal(count(),before+2);await page.getByLabel("Proposed chapter review").getByText("Map handoff",{exact:true}).waitFor();assert.equal(await page.getByLabel("Proposed chapter review").locator(".mc-scene-timeline > li").count(),3);if(screenshots)await page.screenshot({path:path.join(screenshots,"manucraft-chapter-diagram-proposal.png"),fullPage:true});
    waiting=page.waitForEvent("dialog");clicking=page.getByRole("button",{name:"Apply review metadata"}).click();dialog=await waiting;await dialog.accept();await clicking;await page.getByText("Review: applied",{exact:true}).waitFor({timeout:15000});await page.getByText("Saved chapter review",{exact:true}).waitFor();await page.getByLabel("Saved chapter review").getByText("Map handoff",{exact:true}).waitFor();if(screenshots)await page.screenshot({path:path.join(screenshots,"manucraft-chapter-diagram-saved.png"),fullPage:true});
    await choose("Local Coder B","Synthetic Book B");await page.getByText("Book B only: the marble tower stood above a desert.",{exact:true}).waitFor({timeout:10000});assert.equal(await page.getByText("Saved chapter review",{exact:true}).count(),0);assert.equal(await page.getByText("Mara enters the orchard. Leon hands Mara a map. Mara follows the path.",{exact:true}).count(),0);console.log("PASS actual host UI: decline zero starts, exact chapter sequence question/answer, rendered diagram and explicit metadata Apply, Book B isolated.");
  }catch(e){if(screenshots)await page.screenshot({path:path.join(screenshots,"manucraft-chapter-diagram-debug.png"),fullPage:true});console.log("DEBUG",await page.locator("body").innerText());throw e;}finally{await context.close();}
}

let exitCode = 0;
try {
  buildOut = process.env.PLUGIN_BUILD_OUT
    ? path.resolve(process.env.PLUGIN_BUILD_OUT)
    : mkdtempSync(path.join(os.tmpdir(), "kollab-plugins-"));
  if (!process.env.PLUGIN_REUSE_BUILD) execFileSync(process.execPath, ["scripts/build.mjs", "--outDir", buildOut], {
    cwd: frontendRoot,
    stdio: "inherit",
    timeout: 600000,
  });
  indexBytes = readFileSync(path.join(buildOut, "index.html"));
  const importMap = /<script type="importmap">([\s\S]*?)<\/script>/.exec(indexBytes.toString("latin1"));
  assert.ok(importMap, "the built index.html carries an import map");
  pageCsp = `script-src 'self' 'sha256-${sha256(Buffer.from(importMap[1], "latin1"), "base64")}'`;
  server = http.createServer(serve);
  await new Promise((listening) => server.listen(0, "127.0.0.1", listening));
  origin = `http://127.0.0.1:${server.address().port}`;
  await assertMalformedPathIsGeneric(server.address().port);
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  if (candidate) {
    if(process.env.MANUCRAFT_CHAPTER_REVIEW_PROOF==="1") await chapterReviewFlow();
    else if(process.env.GENERATED_PLUGIN_RENDER_ONLY==="1") await generatedRenderFlow();
    else if(privateRead) await privateReadFlow();
    else if (process.env.MANUCRAFT_WORKSPACE_PROOF === "1") await creatorJointFlow();
    else await manucraftHandoffFlow();
  } else if (process.env.PLUGIN_CSS_WARNING_ONLY === "1") {
    await pluginCssWarningFlow();
    console.log("plugin CSS scope browser proof: install review shows the unscoped selector warning");
  } else {
    await desktopFlow();
  }
  if (!candidate && process.env.PLUGIN_CSS_WARNING_ONLY !== "1" && process.env.PLUGIN_DESKTOP_ONLY !== "1") {
    await tabletFlow();
    await phoneFlow();
    await livePluginRemovalFlow();
    await throwingBundleFlow();
    await pluginsOffFlow();
  }
  assert.ok(chatStreamRequests > 0, "the open chat reads its stream from the fixture");
  assert.deepEqual(problems, [], "no page errors or CSP violations");
  if (!candidate && process.env.PLUGIN_CSS_WARNING_ONLY !== "1") {
    console.log(process.env.PLUGIN_DESKTOP_ONLY === "1"
      ? "plugins acceptance: desktop Hello view, page and dialog pass at 1440 px"
      : "plugins acceptance: Hello view, page and dialog pass at 1440, 820 and 390 px; live removal, throwing bundle and plugins=off pass");
  }
} catch (error) {
  exitCode = 1;
  console.error(error);
  for (const problem of problems) console.error(problem);
} finally {
  await browser?.close();
  for (const stream of [...chatStreams, ...pluginEventStreams]) stream.destroy();
  if (server) await new Promise((closed) => server.close(closed));
  if (!process.env.PLUGIN_BUILD_OUT && buildOut) rmSync(buildOut, { recursive: true, force: true });
}
process.exitCode = exitCode;
