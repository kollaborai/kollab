// Harness sign-in status on Settings > Providers rows (#2342), in a real browser:
// each status label shows, stays inside its row, and nothing overflows at 390, 820
// and 1280px in both themes. Fake API, no engine.
// Run: node tests/providers-sign-in-2342.browser.mjs (CHROME_PATH picks the browser;
// PROVIDERS_SIGN_IN_SHOTS=<dir> writes screenshots).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const shots = process.env.PROVIDERS_SIGN_IN_SHOTS;
const errors = [];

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
  const origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH ?? chromium.executablePath() });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.setDefaultNavigationTimeout(120_000);
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) errors.push(`${message.text()} ${message.location()?.url ?? ""}`); });
  await page.goto(`${origin}/tests/acceptance/providers-sign-in-2342.html`, { waitUntil: "domcontentloaded" });
  await page.getByText("Not Signed In").first().waitFor();

  for (const theme of ["dark", "light"]) {
    await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
    for (const width of [390, 820, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const seen = await page.evaluate(() => {
        const rows = {};
        for (const name of ["Claude Code", "Codex", "Research harness with a very long provider name", "Gemini", "Anthropic API"]) {
          const row = document.querySelector(`button[aria-label="${name}"]`);
          if (!row) { rows[name] = null; continue; }
          const box = row.getBoundingClientRect();
          const label = [...row.querySelectorAll("span")].find((s) => /^(Not )?Signed In$/.test(s.textContent ?? ""));
          const lb = label?.getBoundingClientRect();
          rows[name] = {
            label: label?.textContent ?? "",
            inside: lb ? lb.left >= box.left && lb.right <= box.right + 0.5 : true,
          };
        }
        return { documentWidth: document.documentElement.scrollWidth, rows, detail: document.body.textContent.includes("Harness · Signed In · Agent app") };
      });
      const where = `${theme} ${width}px`;
      assert.ok(seen.documentWidth <= width, `${where}: page overflows (${seen.documentWidth})`);
      assert.equal(seen.rows["Claude Code"]?.label, "Signed In", where);
      assert.equal(seen.rows.Codex?.label, "Not Signed In", where);
      assert.equal(seen.rows["Research harness with a very long provider name"]?.label, "Not Signed In", where);
      if (width >= 820) assert.ok(seen.detail, `${where}: the selected harness detail shows its status`);
      assert.equal(seen.rows.Gemini?.label, "", `${where}: an unchecked harness shows no status`);
      assert.equal(seen.rows["Anthropic API"]?.label, "", `${where}: a direct connection shows no status`);
      for (const [name, row] of Object.entries(seen.rows)) assert.ok(row?.inside, `${where}: ${name} label leaves its row`);
      if (shots) {
        await mkdir(shots, { recursive: true });
        await page.screenshot({ path: path.join(shots, `providers-sign-in-${theme}-${width}.png`), fullPage: true });
      }
    }
  }
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS harness sign-in labels at 390, 820, 1280px in dark and light${shots ? `; shots in ${shots}` : ""}`);
} finally {
  await browser?.close();
  await vite.close();
}
