// Browser proof for OpenCode selection, managed installation and automatic recheck (#3497).
// Run from the repository root: node packages/kollabor-webui/frontend/tests/opencode-install-3497-browser-proof.mjs [output-folder]
// Passing an output folder writes screenshots of the selection, Install control, progress and rechecked states.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { ownViteServer } from "./vite-bundled.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputDir = process.argv[2];
const browserErrors = [];
const externalRequests = [];
const vite = await ownViteServer({
  root: frontendRoot,
  configFile: false,
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.join(frontendRoot, "src"),
      "@aliimam/icons": path.join(frontendRoot, "node_modules/@aliimam/icons/dist/index.mjs"),
    },
  },
  optimizeDeps: { entries: ["tests/providers-area-2330.fixture.tsx"] },
  base: "./",
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;

const capture = async (page, name) => {
  if (!outputDir) return;
  const target = path.join(path.resolve(outputDir), name);
  await mkdir(path.dirname(target), { recursive: true });
  await page.screenshot({ path: target, animations: "disabled", fullPage: true });
};

try {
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
  page.setDefaultNavigationTimeout(120_000);
  page.on("pageerror", (error) => browserErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") browserErrors.push(message.text());
  });
  await page.route("**/*", async (route) => {
    const requested = new URL(route.request().url());
    if (requested.origin !== origin) {
      externalRequests.push(requested.href);
      await route.abort();
      return;
    }
    await route.continue();
  });

  await page.goto(`${origin}/tests/providers-area-2330.fixture.html?state=opencode`, { waitUntil: "commit" });
  await page.waitForFunction(() => typeof window.setProvidersProofState === "function", null, { timeout: 90_000 });
  await page.getByRole("button", { name: "Add Provider" }).click();
  const dialog = page.getByRole("dialog", { name: "Add Provider" });
  await dialog.waitFor({ state: "visible" });
  const openCode = dialog.getByRole("button", { name: /OpenCode/ });
  await openCode.click();
  assert.equal(await openCode.getAttribute("aria-pressed"), "true", "OpenCode should be selected");
  await capture(page, "opencode-install-selection.png");

  await dialog.getByRole("button", { name: "Next" }).click();
  assert.equal(await dialog.getByRole("textbox", { name: "Name" }).inputValue(), "OpenCode");
  await dialog.getByRole("button", { name: "Next" }).click();
  assert.equal(await dialog.getAttribute("data-step"), "connect");
  assert.equal(await dialog.getByRole("textbox", { name: "Command" }).inputValue(), "opencode");
  await dialog.getByRole("button", { name: "Check Connection" }).click();

  const install = dialog.locator('[aria-label="Install Adapter"]');
  await install.waitFor({ state: "visible", timeout: 5_000 });
  assert.match(await install.innerText(), /Kollab needs to install the OpenCode adapter\./);
  assert.equal(await install.getByRole("button", { name: "Install", exact: true }).count(), 1);
  await capture(page, "opencode-install-control.png");

  await install.getByRole("button", { name: "Install", exact: true }).click();
  await install.getByRole("button", { name: "Installing…" }).waitFor({ state: "visible" });
  await page.waitForFunction(() => window.openCodeInstallProof?.installs === 1);
  await capture(page, "opencode-install-progress.png");

  await page.evaluate(() => window.openCodeInstallProof.finishInstall());
  await page.waitForFunction(() => window.openCodeInstallProof?.checks === 2);
  await dialog.getByRole("status").filter({ hasText: "Connected after install." }).waitFor({ state: "visible" });
  assert.equal(await dialog.locator('[aria-label="Install Adapter"]').count(), 0, "the successful recheck should remove the Install control");
  await capture(page, "opencode-install-rechecked.png");

  assert.deepEqual(browserErrors, [], browserErrors.join(" | "));
  assert.deepEqual(externalRequests, [], "browser attempted an external request");
  console.log("PASS OpenCode Add Provider install control, progress and automatic connection recheck");
} finally {
  await browser?.close();
  await vite.close();
}
