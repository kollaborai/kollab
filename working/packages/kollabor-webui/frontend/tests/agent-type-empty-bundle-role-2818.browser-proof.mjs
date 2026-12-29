// Run from the frontend: node tests/agent-type-empty-bundle-role-2818.browser-proof.mjs <output-folder>
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const outputDir = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  clearScreen: false,
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;

try {
  await vite.listen();
  const address = vite.httpServer?.address();
  assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultNavigationTimeout(120_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`http://127.0.0.1:${address.port}/tests/agent-type-empty-bundle-role-2818.fixture.html`, {
    waitUntil: "domcontentloaded",
  });
  const pane = page.getByRole("main");
  await pane.getByText("Bundled Role", { exact: true }).waitFor({ state: "visible" });
  await pane.getByText("koordinator", { exact: true }).waitFor({ state: "visible" });
  await pane.getByText("No shared types yet.", { exact: true }).waitFor({ state: "visible" });
  await pane.getByText("Its prompt can be copied into a shared type from Session.").waitFor({ state: "visible" });
  assert.deepEqual(errors, [], errors.join(" | "));
  if (outputDir) {
    await mkdir(path.resolve(outputDir), { recursive: true });
    await page.screenshot({
      path: path.join(path.resolve(outputDir), "agent-type-empty-bundle-role-2818.png"),
      animations: "disabled",
      fullPage: true,
    });
  }
  console.log("Empty Agent Type bundled-role browser proof passed.");
} finally {
  await browser?.close();
  await vite.close();
}
