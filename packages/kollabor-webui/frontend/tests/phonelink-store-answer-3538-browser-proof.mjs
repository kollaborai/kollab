// Run against a freshly built store page: node tests/phonelink-store-answer-3538-browser-proof.mjs <shots>
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../desktop/mobile");
const shots = path.resolve(process.argv[2]);
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
const server = createServer(async (req, res) => {
  const file = path.join(root, new URL(req.url, "http://localhost").pathname);
  const body = await readFile(file).catch(() => null);
  res.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  res.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
await mkdir(shots, { recursive: true });
let browser;
try {
  browser = await chromium.launch({ ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  for (const width of [390, 820, 1440]) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: "reduce" });
    const page = await context.newPage();
    await page.addInitScript(() => {
      window.__mode = "answer"; window.__posts = [];
      window.__KOLLAB_NOTIFICATIONS__ = { platform: "ios", enable: async () => null, onOpen: async (open) => { window.__tap = open; return () => {}; } };
      let next = window.fetch.bind(window);
      Object.defineProperty(window, "fetch", { configurable: true, set: (value) => { next = value; }, get: () => async (input, init) => {
        const pathname = new URL(input instanceof Request ? input.url : String(input), location.href).pathname;
        if (pathname === "/sessions/demo-session/permissions") {
          if (window.__mode === "offline") throw new TypeError("offline");
          return Response.json({ pending_prompts: [{ tool_id: "tool-1", permission_id: "new" }] });
        }
        if (pathname === "/sessions/demo-session/permission") { window.__posts.push(JSON.parse(init.body)); return Response.json({ ok: true }); }
        return next(input, init);
      } });
    });
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    await page.evaluate(() => { history.replaceState(null, "", "/index.html"); document.documentElement.classList.remove("kollab-phone-demo"); document.querySelector(".kollab-phone-banner")?.remove(); });
    await page.evaluate(() => window.__tap({ session: "demo-session", approval: "new", answer: "deny", at: Date.now() }));
    await page.waitForFunction(() => window.__posts.length === 1);
    assert.equal((await page.evaluate(() => window.__posts[0])).permission_id, "new");
    await page.evaluate(() => window.__tap({ session: "demo-session", approval: "old", answer: "deny", at: Date.now() }));
    await page.getByText(/no longer waits for this approval/).waitFor();
    assert.equal(await page.evaluate(() => window.__posts.length), 1);
    await page.screenshot({ path: path.join(shots, `3538-stale-${width}.png`), animations: "disabled" });
    await page.evaluate(() => { window.__mode = "offline"; window.__tap({ session: "demo-session", approval: "new", answer: "deny", at: Date.now() }); });
    await page.getByText("Your computer is offline. Nothing was approved.").waitFor();
    await page.screenshot({ path: path.join(shots, `3538-offline-${width}.png`), animations: "disabled" });
    // Face ID refuses: nothing is sent, and the chat says why.
    await page.evaluate(() => {
      window.__mode = "answer";
      window.__TAURI_INTERNALS__ = { invoke: async (name) => {
        if (name === "plugin:biometric|status") return { isAvailable: true, biometryType: 2 };
        throw new Error("cancelled");
      } };
      window.__tap({ session: "demo-session", approval: "new", answer: "allow", at: Date.now() });
    });
    await page.getByText("Approval needs Face ID.").waitFor();
    assert.equal(await page.evaluate(() => window.__posts.length), 1);
    await page.screenshot({ path: path.join(shots, `3538-refused-${width}.png`), animations: "disabled" });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 0, `overflow ${overflow}`);
    console.log(`PASS: ${width}px exact answer; stale, offline and refused notices; overflow ${overflow}`);
    await context.close();
  }
} finally { await browser?.close(); server.close(); }
