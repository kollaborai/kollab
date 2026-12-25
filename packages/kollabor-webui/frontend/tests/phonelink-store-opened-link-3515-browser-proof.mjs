// Exercises the packaged mobile page with made-up invitations and a demo-backed computer.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createHash, generateKeyPairSync } from "node:crypto";
import { copyFile, mkdir, readFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobile = path.resolve(frontend, "../../../desktop/mobile");
const shots = path.resolve(process.argv[2]);
const store = path.join(path.dirname(shots), "store-proof-3515");
await mkdir(store, { recursive: true });
await mkdir(shots, { recursive: true });
const build = spawnSync(process.execPath, ["scripts/build-store.mjs"], { cwd: frontend, env: { ...process.env, KOLLAB_STORE_OUT: store }, stdio: "inherit" });
assert.equal(build.status, 0, "store build");
for (const file of ["index.html", "app.js", "invite.js"]) await copyFile(path.join(mobile, file), path.join(store, file));
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
const server = createServer(async (request, response) => {
  const pathname = new URL(request.url, "http://127.0.0.1").pathname;
  const file = path.resolve(store, `.${pathname}`);
  if (!file.startsWith(`${store}${path.sep}`)) return response.writeHead(403).end();
  const data = await readFile(file).catch(() => null);
  response.writeHead(data ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" }).end(data ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: ["--no-sandbox"] });
const host = generateKeyPairSync("ed25519").publicKey.export({ type: "spki", format: "der" }).subarray(-32).toString("hex");
const fingerprint = createHash("sha256").update("kollab-phonelink-fingerprint/1\n").update(Buffer.from(host, "hex")).digest("hex").slice(0, 20).toUpperCase().match(/.{4}/g).join("-");
const invite = `https://kollabor.ai/relay/v1/phone/#${new URLSearchParams({ v: "1", id: "a".repeat(32), room: "b".repeat(64), host, expires: "253402300799", review: "1" })}`;
try {
  for (const width of [390, 820]) {
    const context = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 1180 }, colorScheme: "dark" });
    await context.route("https://kollabor.ai/**", (route) => route.fulfill({ json: { protocol: "kollab-phonelink/1", ready: true }, headers: { "access-control-allow-origin": "*" } }));
    // A synthetic relay announces a made-up host and leaves approval pending.
    await context.addInitScript((phoneHost) => {
      class RelaySocket {
        static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
        CONNECTING = 0; OPEN = 1; CLOSING = 2; CLOSED = 3;
        readyState = 1; onmessage = null; onerror = null; onclose = null;
        constructor() {
          queueMicrotask(() => this.frame({ type: "challenge", protocol: "kollab-relay/1", origin: location.origin, nonce: "e".repeat(64) }));
        }
        frame(data) { queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(data) })); }
        send(data) {
          const frame = JSON.parse(data);
          if (frame.type !== "register") return;
          this.frame({ type: "registered", protocol: "kollab-relay/1", key: frame.key, session: frame.session });
          this.frame({ type: "peers", peers: [{ key: phoneHost, session: "d".repeat(32) }] });
        }
        close() { this.readyState = 3; }
      }
      window.WebSocket = RelaySocket;
    }, host);
    const page = await context.newPage();
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
    const before = await page.locator("#app").innerText();
    await page.evaluate(() => window.dispatchEvent(new CustomEvent("kollab:opened-link", { detail: "not a link" })));
    assert.equal(await page.locator("#app").innerText(), before);
    await page.evaluate((link) => window.dispatchEvent(new CustomEvent("kollab:opened-link", { detail: link })), invite);
    await page.getByRole("heading", { name: "Where Your Messages Go" }).waitFor();
    await page.getByRole("button", { name: "Agree and Continue" }).click();
    await page.getByText("Approve this phone in PhoneLink on your computer. Check that the codes match.").waitFor({ timeout: 30000 }).catch(async (error) => {
      throw new Error(`${error.message}; body=${JSON.stringify(await page.locator("body").innerText())}`);
    });
    await page.getByText("Your Computer's Fingerprint").waitFor();
    assert.ok((await page.locator("#kollab-phone-shell").innerText()).includes(fingerprint), "fingerprint matches the invite's host key");
    assert.match(await page.locator("#kollab-phone-shell strong").first().innerText(), /^[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$/, "a pairing code is visible");
    assert.equal(await page.evaluate(() => localStorage.getItem("kollab.phone.directory")), "https://kollabor.ai/relay/v1/phone/");
    await page.close();

    const paired = await context.newPage();
    // The real store UI uses a demo transport as a stand-in for a paired computer.
    await paired.route("**/dist/phonelink/app/phone-app.js", async (route) => {
      await paired.evaluate(() => {
        history.replaceState(null, "", "/index.html");
        window.__KOLLAB_APP__ = { ...window.__KOLLAB_APP__, keptLink: true, phoneLink: { getState: () => ({ online: true, computer: { name: "Studio Computer", lastSeen: null } }), unpair: async () => {}, closeTransport: () => {} } };
      });
      await route.continue();
    });
    await paired.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    const dialog = paired.getByRole("dialog", { name: "This phone is already paired" });
    await dialog.waitFor({ timeout: 60000 });
    assert.equal(await paired.evaluate(() => window.__KOLLAB_APP__.keptLink), false);
    await dialog.getByRole("button", { name: "Close" }).click();
    await dialog.waitFor({ state: "hidden" });
    await paired.evaluate((link) => {
      localStorage.setItem("kollab.phonelink.identity.v1", "saved");
      window.dispatchEvent(new CustomEvent("kollab:opened-link", { detail: link }));
    }, invite);
    await dialog.waitFor();
    assert.equal(await paired.evaluate(() => localStorage.getItem("kollab.phonelink.identity.v1")), "saved");
    await paired.screenshot({ path: path.join(shots, `3515-kept-link-${width}.png`), animations: "disabled" });
    const box = await dialog.boundingBox();
    console.log(`PASS ${width}px consent, fingerprint, approval and kept link dialog: x=${Math.round(box.x)} width=${Math.round(box.width)}`);
    await dialog.getByRole("button", { name: "Open Computers" }).click();
    await paired.getByRole("button", { name: "Unpair This Phone" }).waitFor();
    await context.close();
  }
} finally { await browser.close(); await new Promise((resolve) => server.close(resolve)); }
