// Browser proof for remote Provider settings: adapter installation progress and its connected result.
// Run from the frontend: node tests/remote-adapter-install-3994-browser-proof.mjs [output-folder]
// Omit the output folder to verify both states without writing screenshots.
// CHROME_PATH and PLAYWRIGHT_CORE_PATH select local browser installs.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { ownViteServer } from "./vite-bundled.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const browserErrors = [];
const vite = await ownViteServer({
  root: frontendRoot,
  configFile: false,
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.join(frontendRoot, "src"), "@aliimam/icons": path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs") } },
  optimizeDeps: { entries: ["tests/remote-adapter-install-3994.fixture.tsx"] },
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;

try {
  if (outputDir) await mkdir(outputDir, { recursive: true });
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") browserErrors.push(message.text());
  });
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).origin !== origin) {
      browserErrors.push(`External request: ${route.request().url()}`);
      await route.abort();
      return;
    }
    await route.continue();
  });

  const response = await page.goto(`${origin}/tests/remote-adapter-install-3994.fixture.html`, { waitUntil: "commit" });
  assert.equal(response?.status(), 200, "remote Provider settings fixture must load");
  const settings = page.getByRole("region", { name: "Remote Provider settings" });
  await settings.waitFor({ state: "visible", timeout: 90_000 });
  await settings.getByRole("heading", { name: "Codex CLI", exact: true }).waitFor({ state: "visible" });

  await settings.getByRole("button", { name: "Install", exact: true }).click();
  const installing = page.getByRole("button", { name: "Installing…", exact: true });
  await installing.waitFor({ state: "visible" });
  await page.waitForFunction(() => window.getRemoteAdapterProofState?.().requests.length === 1);
  if (outputDir) await page.screenshot({ path: path.join(outputDir, "remote-adapter-install-3994-installing.png"), fullPage: true, animations: "disabled" });

  await page.getByRole("status").filter({ hasText: "Connected." }).waitFor({ state: "visible", timeout: 15_000 });
  assert.equal(await page.getByRole("button", { name: "Installing…", exact: true }).count(), 0, "settled install should leave progress state");
  assert.equal(await settings.getByRole("button", { name: "Install", exact: true }).count(), 0, "settled install should remove the missing-adapter action");
  const requests = await page.evaluate(() => window.getRemoteAdapterProofState().requests);
  assert.deepEqual(requests, [
    { path: "/sessions/agent%40other-device/agent-settings/adapter_install", body: { adapter: "codex-cli" } },
    { path: "/sessions/agent%40other-device/agent-settings/adapter_install_state", body: { adapter: "codex-cli" } },
    { path: "/sessions/agent%40other-device/agent-settings/adapter_install_state", body: { adapter: "codex-cli" } },
  ], "remote install should start on the selected device and poll until done");
  if (outputDir) await page.screenshot({ path: path.join(outputDir, "remote-adapter-install-3994-connected.png"), fullPage: true, animations: "disabled" });
  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  console.log("PASS: remote Provider settings show Installing… and then the connected result after target-device polling.");
} finally {
  await browser?.close();
  await vite.close();
}
