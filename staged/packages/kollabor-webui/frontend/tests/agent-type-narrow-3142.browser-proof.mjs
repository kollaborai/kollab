// Run from the frontend: node tests/agent-type-narrow-3142.browser-proof.mjs <output-folder>
// Builds a self-contained fixture; no Kollab service or web server is required.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { build } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const output = path.resolve(process.argv[2] ?? "artifacts");
const temp = await mkdtemp(path.join(os.tmpdir(), "agent-type-proof-"));
let browser;
try {
  await build({ configFile: false, base: "./", plugins: [react(), tailwindcss()], resolve: { alias: { "@": path.resolve("src") } }, build: { outDir: temp, emptyOutDir: false, rollupOptions: { input: path.resolve("tests/agent-type-narrow-3142.fixture.html") } }, logLevel: "error" });
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? "/usr/bin/chromium", args: ["--no-sandbox", "--allow-file-access-from-files"] });
  await mkdir(output, { recursive: true });
  for (const width of [390, 820]) {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    await page.goto(pathToFileURL(path.join(temp, "tests/agent-type-narrow-3142.fixture.html")).href);
    await page.getByText("Edit Agent Type", { exact: true }).waitFor();
    const list = page.getByTestId("agent-type-choice").first().locator("..");
    const dimensions = await list.evaluate((el) => ({ height: el.clientHeight, scrollHeight: el.scrollHeight }));
    assert.ok(dimensions.height <= 160 && dimensions.scrollHeight > dimensions.height, `type list is bounded at ${width}px`);
    await page.getByTestId("agent-type-choice").last().click();
    await page.getByText("Used By 26 Agents", { exact: true }).waitFor();
    await page.waitForFunction(() => {
      const selected = document.querySelector('[data-testid="agent-type-choice"][aria-pressed="true"]');
      if (!selected) return false;
      const row = selected.getBoundingClientRect();
      const list = selected.parentElement.getBoundingClientRect();
      return row.top >= list.top - 1 && row.bottom <= list.bottom + 1;
    });
    await page.getByRole("button", { name: "Use For coder" }).waitFor();
    await page.screenshot({ path: path.join(output, `agent-type-3142-${width}.png`), animations: "disabled" });
    await page.close();
  }
  console.log("Agent Type narrow layout browser proof passed at 390px and 820px.");
} finally {
  await browser?.close();
  await rm(temp, { recursive: true, force: true });
}
