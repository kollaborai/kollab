import assert from "node:assert/strict";
import { mkdir, mkdtemp } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const dir = "/tmp/kollab-harness-install-3885";
await mkdir(dir, { recursive: true });
const cache = await mkdtemp(path.join(os.tmpdir(), "kollab-3885-vite-"));
let server, browser;
try {
  const vite = await openVite({ cacheDir: cache, configLoader: "runner", optimizeDeps: { entries: ["tests/acceptance/issue-3885-harness-install.fixture.tsx"], exclude: ["@aliimam/icons"] } });
  server = vite.server;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage();
  for (const theme of ["dark", "light"]) for (const width of [390, 820, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${vite.baseUrl}/tests/acceptance/issue-3885-harness-install.html`, { waitUntil: "domcontentloaded", timeout: 180000 });
    await page.evaluate(mode => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
    await page.getByRole("button", { name: "Install Claude Code" }).waitFor();
    const geometry = await page.evaluate(() => {
      const dialog = document.querySelector('[role="dialog"]');
      const box = dialog.getBoundingClientRect();
      return { width: document.documentElement.scrollWidth, inside: [...dialog.querySelectorAll("button, input")].every(el => { const r=el.getBoundingClientRect(); return r.width === 0 || (r.left >= box.left - 0.5 && r.right <= box.right + 0.5); }) };
    });
    assert.ok(geometry.width <= width && geometry.inside, `${theme} ${width}: ${JSON.stringify(geometry)}`);
    await page.screenshot({ path: path.join(dir, `${theme}-${width}.png`), animations: "disabled" });
  }
  console.log(`PASS mock availability layout: 390, 820, 1440 in dark and light; ${dir}`);
} finally { await browser?.close(); await server?.close(); }
