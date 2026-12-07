// Run after `npm run build:store` with:
//   node tests/phonelink-store-app-2147-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Serves the generated Tauri frontend locally, starts it through its real mobile
// entry point, and captures the bundled app with an offline paired computer.
import assert from "node:assert/strict";
import { access, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-2147-proof"),
);

for (const asset of [
  "loader.js",
  "dist/phonelink/app/phone-app.js",
  "dist/phonelink/app/phone-app.css",
]) {
  await access(path.join(mobileRoot, asset));
}

const server = await createServer({
  configFile: false,
  root: mobileRoot,
  logLevel: "error",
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

  const captures = [
    { label: "desktop", width: 1280, height: 900 },
    { label: "tablet", width: 820, height: 1180 },
    { label: "phone", width: 390, height: 844 },
  ];
  for (const capture of captures) {
    for (const theme of ["dark", "light"]) {
      const context = await browser.newContext({
        viewport: { width: capture.width, height: capture.height },
        colorScheme: theme,
        hasTouch: capture.label === "phone",
      });
      try {
        await context.addInitScript(() => {
          localStorage.setItem("kollab.phone.directory", "https://computer.test/relay/v1/phone/");
          localStorage.setItem("kollab.phonelink.identity.v1", JSON.stringify({
            id: "1".repeat(32),
            room: "2".repeat(64),
            host: "3".repeat(64),
            seed: "4".repeat(64),
            expires: 4102444800,
            approved: true,
          }));
        });
        const page = await context.newPage();
        const pageErrors = [];
        page.on("pageerror", (error) => pageErrors.push(error.message));
        await page.goto(`http://127.0.0.1:${address.port}/index.html`, { waitUntil: "load" });

        let appMounted = true;
        try {
          await page.locator("#root > *").first().waitFor({ state: "visible", timeout: 10000 });
        } catch {
          appMounted = false;
        }
        const root = await page.locator("#root").evaluate((element) => ({
          children: element.childElementCount,
          text: element.innerText.trim(),
          bounds: element.getBoundingClientRect().toJSON(),
        }));
        const key = `store-phone-${capture.label}-${theme}`;
        await page.screenshot({ path: path.join(screenshotDir, `${key}.png`), animations: "disabled" });
        assert.ok(
          appMounted && root.children > 0 && root.text && root.bounds.width > 0 && root.bounds.height > 0,
          `${key}: bundled phone app did not render visible content; root=${JSON.stringify(root)}; pageErrors=${JSON.stringify(pageErrors)}`,
        );
        assert.deepEqual(pageErrors, [], `${key}: bundled phone app raised a page error`);
        console.log(`PASS ${key}: bundled app rendered ${root.children} root child(ren).`);
      } finally {
        await context.close();
      }
    }
  }
} finally {
  await browser?.close();
  await server.close();
}
