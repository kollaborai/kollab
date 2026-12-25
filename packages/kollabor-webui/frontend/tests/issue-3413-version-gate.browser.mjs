// Run: node tests/issue-3413-version-gate.browser.mjs <screenshot-directory>
// Bundles the real store loader with a simulated old computer; CHROME_PATH selects Chromium.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { build } from "vite";
import { chromium } from "playwright-core";

const output = path.resolve(process.argv[2] ?? "dist/issue-3413-proof");
const result = await build({
  configFile: false,
  define: { __KOLLAB_STORE_BUILD__: "true" },
  build: { write: false, lib: { entry: "src/phonelink/loader/main.ts", formats: ["es"] } },
  plugins: [{
    name: "old-computer",
    enforce: "pre",
    resolveId(source) { if (source === "../phone-transport") return "\0old-computer"; },
    load(id) {
      if (id !== "\0old-computer") return;
      return `
        export async function phoneIdentity() { return { host: "computer" }; }
        export async function hostFingerprint() { return "fingerprint"; }
        export class PhoneTransport {
          constructor(identity, callback) { this.callback = callback; }
          async connect() { this.callback("version-gate", null, { outcome: "host-too-old", kollabVersion: "0.30.0" }); }
          reportDiagnostic() {} close() {} async unpair() {}
        }
      `;
    },
  }],
});
await mkdir(output, { recursive: true });
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: "dark" });
  await page.setContent('<meta name="viewport" content="width=device-width, initial-scale=1"><body style="background:#101215;color:#e8eaed;font-family:sans-serif;margin:0"><div id="kollab-phone-shell"></div><div id="root"></div></body>');
  await page.addScriptTag({ type: "module", content: (Array.isArray(result) ? result[0] : result).output.find((item) => item.type === "chunk" && item.isEntry).code });
  await page.getByRole("alert").waitFor();
  assert.match(await page.getByRole("alert").innerText(), /press Update Now, then try again/);
  assert.equal(await page.getByRole("button", { name: "Try Again" }).count(), 1);
  assert.equal(await page.getByText("Copy Command").count(), 0);
  await page.screenshot({ path: path.join(output, "issue-3413-old-computer.png") });
  console.log("Old computer screen captured: issue-3413-old-computer.png");
} finally {
  await browser.close();
}
