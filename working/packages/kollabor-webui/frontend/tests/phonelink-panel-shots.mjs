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

const failures = [];
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  for (const [name, width, height] of [
    ["390", 390, 844],
    ["820", 820, 1180],
    ["1280", 1280, 860],
  ]) {
    for (const mode of ["local", "remote", "phone", "store"]) {
      const remote = mode === "remote";
      const onPhone = mode === "phone" || mode === "store";
      const label = `${mode === "local" ? "" : `${mode} `}${name}px`;
      const context = await browser.newContext({ viewport: { width, height } });
      await context.addInitScript((store) => {
        localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
        localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
        if (store) {
          globalThis.__KOLLAB_APP__ = {
            phoneLink: {
              getState: () => ({ online: true, computer: { name: "Studio Mac", lastSeen: null } }),
              unpair: async () => {},
              closeTransport: () => {},
            },
          };
        }
      }, mode === "store");
      const page = await context.newPage();
      let remoteStateRequests = 0;
      page.on("console", (message) => {
        const expectedRemoteRefusal =
          remote && message.text() === "Failed to load resource: the server responded with a status of 403 (Forbidden)";
        if (message.type() === "error" && !expectedRemoteRefusal) {
          failures.push(`${label}: browser console error: ${message.text()}`);
        }
      });
      page.on("pageerror", (error) => failures.push(`${label}: page error: ${error.message}`));
      await page.route("**/*", (route) => {
        const request = route.request();
        const url = new URL(request.url());
        const engine = ["7433", "8080"].includes(url.port);
        const apiRequest = engine ||
          (url.origin === base && ["fetch", "xhr"].includes(request.resourceType()));
        const pathname = url.pathname.replace(/^\/api(?=\/)/, "");
        if (engine && request.method() === "OPTIONS") {
          return route.fulfill({ status: 204, headers: corsHeaders });
        }
        if (remote && apiRequest && request.method() === "GET" && pathname === "/phonelink") {
          remoteStateRequests += 1;
          return route.fulfill({
            status: 403,
            contentType: "application/json",
            headers: { "access-control-allow-origin": base },
            body: JSON.stringify({ detail: remoteMessage }),
          });
        }
        if (
          (engine || url.origin === base) &&
          url.pathname.endsWith("/events")
        ) {
          return route.fulfill({
            status: 200,
            contentType: "text/event-stream",
            headers: engine ? { "access-control-allow-origin": base } : {},
            body: "",
          });
        }
        if (
          engine ||
          (url.origin === base && ["fetch", "xhr"].includes(request.resourceType()))
        ) {
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            headers: engine ? { "access-control-allow-origin": base } : {},
            body: JSON.stringify(answer(url, request.method())),
          });
        }
        return url.origin === base ? route.continue() : route.abort();
      });
      await page.goto(onPhone ? `${base}/relay/v1/phone/` : base);
      if (width < 1024) {
        await page.getByRole("button", { name: /sidebar/i }).first().click().catch(() => {});
      }
      await page.getByText("Demo", { exact: false }).first().click({ timeout: 8000 }).catch(() => {});
      await page.waitForTimeout(800);
      await page.getByRole("button", { name: "Settings" }).first().click();
      const area = mode === "store" ? "Computers" : "PhoneLink";
      await page.getByRole("button", { name: area }).click();
      await page.getByRole("tabpanel", { name: area }).waitFor({ state: "visible" });
      if (remote) {
        const heading = page.getByRole("heading", { name: "Manage PhoneLink on Your Computer" });
        await heading.waitFor();
        const panelText = await heading.locator("..").innerText();
        if (
          !panelText.includes("Open PhoneLink in Kollab on your computer") ||
          /Create a QR Code|Link a Phone|Checking your connection|Try Again/.test(panelText)
        ) {
          failures.push(`${label}: remote 403 did not show only the management message`);
        }
        if (remoteStateRequests !== 1) {
          failures.push(`${label}: expected one remote 403 state request, saw ${remoteStateRequests}`);
        }
      } else {
        await page.getByText("Your Phones").waitFor();
        const panelText = await page.locator("body").innerText();
        if (/wireguard|advanced connection settings|manual peer/i.test(panelText)) {
          failures.push(`${label}: retired WireGuard settings are visible`);
        }
        if (onPhone && /Manage PhoneLink on Your Computer/.test(panelText)) {
          failures.push(`${label}: the phone shows the computer-only note instead of the manager`);
        }
        if (onPhone && !/Approve Phone/.test(panelText)) {
          failures.push(`${label}: the phone cannot approve the waiting phone`);
        }
        if (mode === "store" && !/Paired Computer[\s\S]*Studio Mac[\s\S]*Create a QR Code/.test(panelText)) {
          failures.push(`${label}: the store app lost its Paired Computer section above the manager`);
        }
        await page.getByRole("button", { name: "Link a Phone" }).click();
        await page.getByText("Computer fingerprint:").waitFor();
      }
      const screenshot = `phonelink-panel-${mode === "local" ? "" : `${mode}-`}${name}.png`;
      await page.screenshot({ path: path.join(out, screenshot) });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth,
      );
      if (overflow) failures.push(`${label}: horizontal overflow`);
      console.log(label, overflow ? "OVERFLOW" : `no horizontal overflow (${screenshot})`);
      await context.close();
    }
  }
} finally {
  if (browser) await browser.close();
  await new Promise((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()));
  });
}
if (failures.length) throw new Error(failures.join("; "));
