// Browser proof for #2156: the store phone app's Settings > Computers panel and both unpair
// confirm dialogs at 390x844 and 820x1180, from the built dist.
//   npm run build && node tests/phonelink-unpair-2156-browser-proof.mjs <screenshot-directory>
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { chromium } from "playwright-core";

const root = path.resolve("dist");
const out = path.resolve(process.argv[2] ?? "2156-shots");
fs.mkdirSync(out, { recursive: true });
const types = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".ttf": "font/ttf" };
const server = http.createServer((req, res) => {
  // The phone app is served under /relay/v1/phone/ and its assets resolve beside it.
  const file = path.join(root, new URL(req.url, "http://local").pathname.replace(/^\/relay\/v1\/phone/, ""));
  const target = file.startsWith(root) && fs.existsSync(file) && fs.statSync(file).isFile() ? file : path.join(root, "index.html");
  res.writeHead(200, { "content-type": types[path.extname(target)] ?? "application/octet-stream" });
  fs.createReadStream(target).pipe(res);
}).listen(0, "127.0.0.1");
await new Promise((resolve) => server.on("listening", resolve));
const base = `http://127.0.0.1:${server.address().port}`;
const corsHeaders = { "access-control-allow-origin": base, "access-control-allow-methods": "GET, POST, PUT, DELETE, OPTIONS", "access-control-allow-headers": "authorization, content-type" };
const answer = (url) => {
  const pathname = url.pathname.replace(/^\/relay\/v1\/phone/, "").replace(/^\/api(?=\/)/, "");
  const live = { session_id: "demo-session", name: "Demo", agent: "coder", identity: "local-coder", profile: "default", workspace: "/demo", external: false };
  if (pathname === "/sessions") return { sessions: [live], network: { device: "mac", folder: "/demo", live: true, remote: [], contacts: [], networks: [] }, offline: [], hidden: [] };
  if (pathname === "/sessions/demo-session") return live;
  if (pathname.endsWith("/history")) return { history: [], source: "mirror", stale: false, last_turn_error: null };
  if (pathname.endsWith("/permissions")) return { pending_prompts: [], approval_mode: "trust_all" };
  if (pathname === "/profiles") return { active: "default", providers: [], profiles: [{ name: "default", provider: "openai_responses", model: "gpt-6-luna" }] };
  if (pathname === "/plugins") return { plugins: [] };
  if (pathname === "/prompts/libraries") return { libraries: [], roles: ["default"] };
  if (pathname.startsWith("/prompts/") && pathname.endsWith("/sections")) return { sections: [] };
  if (pathname.startsWith("/prompts/") && pathname.endsWith("/composition")) return { variants: {} };
  return {};
};
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
  for (const [name, width, height] of [["390", 390, 844], ["820", 820, 1180]]) {
    const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
      window.__capturePhoneOnline = true;
      window.__KOLLAB_APP__ = {
        relink: () => {},
        phoneLink: {
          getState: () => ({ online: window.__capturePhoneOnline, computer: { name: "Studio Mac", lastSeen: Date.now() } }),
          unpair: async () => {},
          closeTransport: () => {},
        },
      };
    });
    const page = await context.newPage();
    await page.route("**/*", (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const engine = ["7433", "8080"].includes(url.port);
      const apiRequest = engine || (url.origin === base && ["fetch", "xhr"].includes(request.resourceType()));
      if (engine && request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
      if (apiRequest && url.pathname.endsWith("/events")) return route.fulfill({ status: 200, contentType: "text/event-stream", headers: engine ? { "access-control-allow-origin": base } : {}, body: "" });
      if (apiRequest) return route.fulfill({ status: 200, contentType: "application/json", headers: engine ? { "access-control-allow-origin": base } : {}, body: JSON.stringify(answer(url)) });
      return url.origin === base ? route.continue() : route.abort();
    });
    await page.goto(`${base}/relay/v1/phone/`);
    await page.getByRole("button", { name: /sidebar/i }).first().click().catch(() => {});
    await page.getByText("Demo", { exact: false }).first().click({ timeout: 8000 }).catch(() => {});
    await page.getByRole("button", { name: "Settings" }).first().click();
    await page.getByRole("button", { name: "Computers" }).click();
    await page.getByText("Studio Mac").waitFor();
    await page.mouse.move(4, 4);
    await page.screenshot({ path: path.join(out, `2156-computers-${name}.png`) });

    await page.getByRole("button", { name: "Unpair This Phone" }).click();
    await page.getByText("Unpair from Studio Mac? This phone loses access and its saved data is erased.").waitFor();
    await page.mouse.move(4, 4);
    await page.screenshot({ path: path.join(out, `2156-online-confirm-${name}.png`) });
    await page.keyboard.press("Escape");
    await page.evaluate(() => {
      window.__capturePhoneOnline = false;
      window.dispatchEvent(new Event("kollab-phonelink-state"));
    });
    await page.getByRole("button", { name: "Unpair This Phone" }).click();
    await page.getByText("Your computer is offline. This phone's saved data is erased now, but the computer keeps this phone in its list until you remove it there (Settings > PhoneLink).", { exact: false }).waitFor();
    await page.mouse.move(4, 4);
    await page.screenshot({ path: path.join(out, `2156-offline-confirm-${name}.png`) });
    console.log(`${name}x${height}: captured Computers and both dialogs`);
    await context.close();
  }
} finally {
  if (browser) await browser.close();
  await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
}
