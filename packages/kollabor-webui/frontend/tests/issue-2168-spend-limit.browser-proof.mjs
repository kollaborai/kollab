// Screenshots of Settings > PhoneLink: local setup, the remote 403 note, and the paired phone
// app (#3081), both the browser phone app and the store app with its Paired Computer section.
// The engine is a fixture; the UI is the built app.
//   node tests/phonelink-panel-shots.mjs <screenshot-directory>
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../dist");
const out = process.argv[2] ?? "/tmp/phonelink-panel";
fs.mkdirSync(out, { recursive: true });
const types = {
  ".js": "text/javascript",
  ".css": "text/css",
  ".html": "text/html",
  ".svg": "image/svg+xml",
  ".png": "image/png",
};
const server = http
  .createServer((req, res) => {
    // The phone app path serves the same build (#3081).
    const file = path.join(root, new URL(req.url, "http://x").pathname.replace(/^\/relay\/v1\/phone(?=\/)/, ""));
    const target =
      file.startsWith(root) && fs.existsSync(file) && fs.statSync(file).isFile()
        ? file
        : path.join(root, "index.html");
    res.writeHead(200, {
      "content-type": types[path.extname(target)] ?? "application/octet-stream",
    });
    fs.createReadStream(target).pipe(res);
  })
  .listen(0, "127.0.0.1");
await new Promise((resolve) => server.on("listening", resolve));
const base = `http://127.0.0.1:${server.address().port}`;
const remoteMessage = "Phones can only be managed on the computer running Kollab.";
const corsHeaders = {
  "access-control-allow-origin": base,
  "access-control-allow-methods": "GET, POST, PUT, DELETE, OPTIONS",
  "access-control-allow-headers": "authorization, content-type",
};
const now = Math.floor(Date.now() / 1000);
const fingerprint = "25BD-160D-DC0A-C32E-60E6";
const qr = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 29 29"><rect width="29" height="29" fill="#fff"/><path d="M2 2h7v7H2zM20 2h7v7h-7zM2 20h7v7H2zM12 4h3v3h-3zM12 12h5v5h-5zM20 14h7v3h-7zM14 22h6v3h-6z" fill="#000"/></svg>';
const state = {
  state: "ready",
  message: "",
  network: "home",
  device: "mac",
  phones: [
    {
      id: "a".repeat(32),
      name: "My iPhone",
      linked: true,
      connected: false,
      expires_at: now,
      last_seen: now - 7 * 60,
      fingerprint,
      pending: [],
    },
    {
      id: "b".repeat(32),
      name: "Work Android",
      linked: false,
      connected: false,
      expires_at: now + 240,
      last_seen: null,
      fingerprint,
      pending: [{ key: "c".repeat(64), code: "6C18-4AD3-00A4" }],
    },
  ],
};
globalThis.fixtureSpend = null;
const answer = (url, method) => {
  const pathname = url.pathname.replace(/^\/relay\/v1\/phone(?=\/)/, "").replace(/^\/api(?=\/)/, "");
  if (pathname === "/phonelink" || pathname === "/phonelink/refresh") return state;
  if (pathname === "/phonelink/phones" && method === "POST") {
    return {
      id: "d".repeat(32),
      name: "Tablet",
      expires_at: now + 290,
      fingerprint,
      qr_svg: qr,
    };
  }
  const live = {
    session_id: "demo-session",
    name: "Demo",
    agent: "coder",
    identity: "local-coder",
    profile: "default",
    workspace: "/demo",
    external: false,
    spend_limit: globalThis.fixtureSpend,
  };
  if (pathname === "/sessions") {
    return {
      sessions: [live],
      network: {
        device: "mac",
        folder: "/demo",
        live: true,
        remote: [],
        contacts: [],
        networks: [],
      },
      offline: [],
      hidden: [],
    };
  }
  if (pathname === "/sessions/demo-session") return live;
  if (pathname.endsWith("/history")) {
    return { history: [], source: "mirror", stale: false, last_turn_error: null };
  }
  if (pathname.endsWith("/permissions")) {
    return { pending_prompts: [], approval_mode: "trust_all" };
  }
  if (pathname === "/profiles") {
    return {
      active: "default",
      providers: [],
      profiles: [{ name: "default", provider: "openai_responses", model: "gpt-6-luna" }],
    };
  }
  if (pathname === "/plugins") return { plugins: [] };
  if (pathname === "/prompts/libraries") return { libraries: [], roles: ["default"] };
  if (pathname.startsWith("/prompts/") && pathname.endsWith("/sections")) return { sections: [] };
  if (pathname.startsWith("/prompts/") && pathname.endsWith("/composition")) return { variants: {} };
  return {};
};

const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
try {
  for (const width of [390, 1440]) {
    for (const [name, state] of Object.entries({off:{limit_usd:null,used_usd:0,price_known:true,paused:false}, amount:{limit_usd:5,used_usd:1.2,price_known:true,paused:false}, choices:{limit_usd:5,used_usd:1.2,price_known:true,paused:false}, other:{limit_usd:5,used_usd:1.2,price_known:true,paused:false}, paused:{limit_usd:5,used_usd:5.12,price_known:true,paused:true}, unknownPaused:{limit_usd:5,used_usd:1,price_known:false,paused:true}, unknown:{limit_usd:null,used_usd:0,price_known:false,paused:false}})) {
      globalThis.fixtureSpend = state;
      const context = await browser.newContext({viewport:{width,height:844}});
      await context.addInitScript(() => { localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({step:"done",dismissed:true})); localStorage.setItem("kollab.whats-new.v1", JSON.stringify({seenVersion:"999.999.999"})); });
      const page = await context.newPage();
      await page.route("**/*", route => {
        const request = route.request(); const url = new URL(request.url());
        if (url.origin === base && !["fetch", "xhr"].includes(request.resourceType())) return route.continue();
        if (url.pathname.endsWith("/events")) return route.fulfill({status:200,contentType:"text/event-stream",body:""});
        return route.fulfill({status:200,contentType:"application/json",headers:{"access-control-allow-origin":"*"},body:JSON.stringify(answer(url,request.method()))});
      });
      await page.goto(base);
      if (width < 1024) await page.getByRole("button", {name:/sidebar/i}).first().click().catch(() => {});
      await page.getByText("Demo", {exact:false}).first().click();
      if (width < 1024) await page.getByRole("button", {name:"Session Controls"}).click();
      const row = page.getByRole("button", {name:/Spend Limit:/});
      await row.waitFor();
      if (name === "choices" || name === "other") { await row.click(); if (name === "other") await page.getByRole("button", {name:"Other…"}).click(); }
      if (state.paused) await page.locator('[data-slot="spend-limit-notice"]').waitFor();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
      if (overflow) throw new Error(`${width} ${name}: horizontal overflow`);
      await page.screenshot({path:path.join(out, `${name}-${width}.png`)});
      console.log(`${width} ${name}: no horizontal overflow`);
      await context.close();
    }
  }
} finally { await browser.close(); await new Promise(resolve => server.close(resolve)); }
