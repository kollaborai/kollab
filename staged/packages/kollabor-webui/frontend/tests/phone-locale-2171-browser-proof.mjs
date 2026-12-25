// Run after `npm run build` with:
//   node tests/phone-locale-2171-browser-proof.mjs <screenshot-directory>
// Uses the real PhoneTransport request path with a controlled relay handshake.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phone-locale-2171-proof"),
);
const hostKey = "1".repeat(64);
const phoneHtml = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>PhoneLink locale hello proof</title>
    <style>
      :root { color-scheme: light; font-family: system-ui, sans-serif; color: #1c2430; background: #f4f6f8; }
      * { box-sizing: border-box; }
      body { margin: 0; min-height: 100vh; padding: 20px 16px; }
      main { max-width: 420px; margin: 0 auto; }
      header { margin: 0 0 20px; font-size: 14px; font-weight: 650; }
      section { padding: 20px; border-radius: 16px; background: white; box-shadow: 0 2px 12px #1c243014; }
      h1 { margin: 0 0 8px; font-size: 21px; line-height: 1.25; }
      p { margin: 0 0 18px; color: #4d5867; font-size: 14px; line-height: 1.5; }
      pre { overflow-wrap: anywhere; margin: 0; padding: 14px; border-radius: 10px; background: #eef2f6; color: #17202b; font: 14px/1.6 ui-monospace, monospace; }
      [data-proof-state="ready"] { display: block; }
      [data-proof-state="waiting"] { display: none; }
    </style>
  </head>
  <body>
    <main>
      <header>PhoneLink · Browser proof</header>
      <section id="waiting" data-proof-state="waiting">Connecting…</section>
      <section id="ready" data-proof-state="waiting" aria-live="polite">
        <h1>Authenticated phone hello</h1>
        <p>Locale fields captured from the real PhoneTransport <code>phone_session</code> request before relay encryption.</p>
        <pre id="hello"></pre>
      </section>
    </main>
    <script type="module">
      import { PhoneTransport } from "/src/phonelink/phone-transport.ts";

      const host = "${hostKey}";
      const identity = {
        id: "00000000000000000000000000000000",
        host,
        room: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        approved: true,
        expires: 0,
      };
      const capturedError = "PhoneLink hello captured for browser proof";

      class CapturingPhoneTransport extends PhoneTransport {
        async loadKeys() {
          this.key = "b".repeat(64);
          this.signer = new Uint8Array([1]);
          this.hostBox = new Uint8Array(32);
        }

        async sign() {
          return new Uint8Array([1]);
        }

        async request(method, arguments_) {
          if (method === "phone_session") {
            window.__phoneLocaleHello = arguments_;
            document.querySelector("#hello").textContent = JSON.stringify({
              method,
              timezone: arguments_.timezone,
              language: arguments_.language,
            }, null, 2);
            document.querySelector("#waiting").hidden = true;
            document.querySelector("#ready").dataset.proofState = "ready";
            throw new Error(capturedError);
          }
          return {};
        }

        reportDiagnostic() {}
      }

      const transport = new CapturingPhoneTransport(identity, () => {});
      window.__phoneLocaleProofReady = transport.connect().then(
        () => { throw new Error("PhoneLink connected without reaching the hello request."); },
        (error) => {
          if (error.message !== capturedError) throw error;
          return true;
        },
      );
    </script>
  </body>
</html>`;

const proofPlugin = {
  name: "phone-locale-2171-browser-proof",
  configureServer(server) {
    server.middlewares.use((request, response, next) => {
      if (request.url !== "/") return next();
      response.statusCode = 200;
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end(phoneHtml);
    });
  },
};

const server = await createServer({
  configFile: false,
  root: frontendRoot,
  logLevel: "error",
  plugins: [proofPlugin],
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
});
let browser;

try {
  await mkdir(screenshotDir, { recursive: true });
  await server.listen();
  const address = server.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    locale: "ja-JP",
    timezoneId: "Asia/Tokyo",
  });
  const page = await context.newPage();
  await page.addInitScript((phoneHost) => {
    class ProofSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      CONNECTING = ProofSocket.CONNECTING;
      OPEN = ProofSocket.OPEN;
      CLOSING = ProofSocket.CLOSING;
      CLOSED = ProofSocket.CLOSED;
      readyState = ProofSocket.OPEN;
      onmessage = null;
      onerror = null;
      onclose = null;

      constructor() {
        queueMicrotask(() => this.dispatch({
          type: "challenge",
          protocol: "kollab-relay/1",
          origin: location.origin,
          nonce: "c".repeat(64),
        }));
      }

      dispatch(frame) {
        queueMicrotask(() => this.onmessage?.({ data: JSON.stringify(frame) }));
      }

      send(encoded) {
        const frame = JSON.parse(encoded);
        if (frame.type !== "register") return;
        this.dispatch({
          type: "registered",
          protocol: "kollab-relay/1",
          key: frame.key,
          session: frame.session,
        });
        this.dispatch({
          type: "peers",
          peers: [{ key: phoneHost, session: "d".repeat(32) }],
        });
      }

      close() {
        this.readyState = ProofSocket.CLOSED;
      }
    }

    Object.defineProperty(window, "WebSocket", {
      configurable: true,
      value: ProofSocket,
    });
  }, hostKey);
  await page.goto(`http://127.0.0.1:${address.port}/`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "Authenticated phone hello" }).waitFor();
  const hello = await page.evaluate(async () => {
    await window.__phoneLocaleProofReady;
    return window.__phoneLocaleHello;
  });
  assert.equal(hello.timezone, "Asia/Tokyo", "the authenticated hello should carry the phone time zone");
  assert.equal(hello.language, "ja-JP", "the authenticated hello should carry the phone language");
  assert.equal(await page.locator("#hello").innerText(), '{\n  "method": "phone_session",\n  "timezone": "Asia/Tokyo",\n  "language": "ja-JP"\n}');
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth),
    false,
    "the locale proof should fit the phone viewport",
  );
  await page.screenshot({
    path: path.join(screenshotDir, "phone-locale-2171-authenticated-hello.png"),
    fullPage: true,
  });

  console.log(
    `PASS #2171: PhoneTransport sent Asia/Tokyo and ja-JP in its authenticated phone_session hello; screenshot saved in ${screenshotDir}`,
  );
} finally {
  await browser?.close();
  await server.close();
}
