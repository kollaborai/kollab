/**
 * Usage: node tests/issue-2011-tagged-text-performance-browser-proof.mjs [output-folder] [--no-screenshot]
 *
 * Switches:
 *   [output-folder]   where result.json and the optional screenshot are written
 *   --no-screenshot   run the browser proof and write result.json without capturing pixels
 *   CHROME_PATH       optional Chromium executable; defaults to Playwright's bundled Chromium
 *
 * Compiles the real tagged-text.ts source with Vite's Oxc transform (no Vite config or server),
 * warms the parser, then runs the 200,000-opener single-close and multiple-close cases in Chromium,
 * recording exact output checks and elapsed times. The default run also captures tagged-text-performance.png.
 */
import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { transformWithOxc } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const captureScreenshot = !args.includes("--no-screenshot");
const outputArg = args.find((arg) => arg !== "--no-screenshot");
const outputDir = path.resolve(outputArg ?? path.join(os.tmpdir(), "kollab-issue-2011-tagged-text-proof"));
const sourcePath = path.join(frontendRoot, "src/plugins/tagged-text.ts");
const source = await readFile(sourcePath, "utf8");
const transformed = await transformWithOxc(source, sourcePath, { lang: "ts", target: "es2022" });

await mkdir(outputDir, { recursive: true });

let browser;
try {
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || undefined });
  const page = await browser.newPage({ viewport: { width: 1100, height: 620 }, deviceScaleFactor: 1 });
  await page.setContent(`<!doctype html>
    <html lang="en">
      <head>
        <meta charset="utf-8">
        <title>Plugin tag parser performance</title>
        <style>
          :root { color-scheme: dark; font-family: system-ui, sans-serif; background: #111; color: #f4f4f5; }
          body { margin: 0; padding: 48px; }
          h1 { margin: 0 0 8px; font-size: 28px; }
          p { margin: 0 0 32px; color: #a1a1aa; }
          table { width: 100%; border-collapse: collapse; text-align: left; }
          th, td { padding: 14px 16px; border-bottom: 1px solid #3f3f46; }
          th { color: #a1a1aa; font-size: 13px; font-weight: 600; }
          td:last-child { font-variant-numeric: tabular-nums; }
          #status { display: block; margin-top: 24px; font-weight: 600; }
          #status[data-passed="false"] { color: #fca5a5; }
          #status[data-passed="true"] { color: #86efac; }
        </style>
      </head>
      <body>
        <main>
          <h1>Plugin tag parser performance</h1>
          <p>After one full-size warm-up, timed browser runs use 200,000 unmatched &lt;x&gt; openers with one close and with two closes.</p>
          <p id="warmup">Warm-up: pending</p>
          <table>
            <thead><tr><th>Case</th><th>Output check</th><th>Elapsed</th></tr></thead>
            <tbody id="results"><tr><td colspan="3">Running parser cases…</td></tr></tbody>
          </table>
          <output id="status">Running parser cases…</output>
        </main>
      </body>
    </html>`);
  await page.addScriptTag({ type: "module", content: `${transformed.code}\nwindow.splitPluginTags = splitPluginTags;` });
  await page.waitForFunction(() => typeof window.splitPluginTags === "function");

  const { warmupElapsedMs, results } = await page.evaluate((openerCount) => {
    const cases = [
      { name: "one close", suffix: "</x>", textOpeners: openerCount - 1, tagContent: "" },
      { name: "two closes", suffix: "</x></x>", textOpeners: openerCount - 2, tagContent: "<x></x>" },
    ];
    const warmupStarted = performance.now();
    window.splitPluginTags("<x>".repeat(openerCount) + "</x>", ["x"]);
    const warmupElapsedMs = performance.now() - warmupStarted;
    const results = cases.map((testCase) => {
      const input = "<x>".repeat(openerCount) + testCase.suffix;
      const started = performance.now();
      const parts = window.splitPluginTags(input, ["x"]);
      const elapsedMs = performance.now() - started;
      const textPart = parts.find((part) => part.type === "text");
      const tagPart = parts.find((part) => part.type === "tag");
      return {
        name: testCase.name,
        inputChars: input.length,
        elapsedMs,
        partCount: parts.length,
        partOrderMatches: parts[0]?.type === "text" && parts[1]?.type === "tag",
        textChars: textPart?.text.length ?? 0,
        textMatches: textPart?.text === "<x>".repeat(testCase.textOpeners),
        tagName: tagPart?.name ?? null,
        tagContentChars: tagPart?.content.length ?? 0,
        tagContentMatches: tagPart?.content === testCase.tagContent,
      };
    });
    return { warmupElapsedMs, results };
  }, 200_000);

  const passed = results.every((result) =>
    result.partCount === 2 && result.partOrderMatches && result.textMatches && result.tagName === "x" &&
    result.tagContentMatches && result.elapsedMs < 1500,
  );
  await page.evaluate(({ rows, allPassed, warmupMs }) => {
    document.querySelector("#warmup").textContent = `Full-size warm-up: ${warmupMs.toFixed(1)} ms`;
    document.querySelector("#results").innerHTML = rows.map((row) => `
      <tr>
        <td>${row.name}</td>
        <td>${row.partOrderMatches && row.textMatches && row.tagContentMatches ? "Exact parser output" : "Output mismatch"}</td>
        <td>${row.elapsedMs.toFixed(1)} ms</td>
      </tr>`).join("");
    const status = document.querySelector("#status");
    status.dataset.passed = String(allPassed);
    status.textContent = allPassed
      ? "PASS — exact output and both cases under 1,500 ms"
      : "FAIL — output mismatch or a case exceeded 1,500 ms";
  }, { rows: results, allPassed: passed, warmupMs: warmupElapsedMs });

  await writeFile(
    path.join(outputDir, "result.json"),
    `${JSON.stringify({ passed, budgetMs: 1500, warmupElapsedMs, results }, null, 2)}\n`,
  );
  if (captureScreenshot) await page.screenshot({ path: path.join(outputDir, "tagged-text-performance.png"), fullPage: true });

  for (const result of results) {
    assert.equal(result.partCount, 2, `${result.name}: expected one text part and one tag`);
    assert.equal(result.partOrderMatches, true, `${result.name}: text and tag order changed`);
    assert.equal(result.textMatches, true, `${result.name}: unmatched opener output changed`);
    assert.equal(result.tagName, "x", `${result.name}: expected the x tag`);
    assert.equal(result.tagContentMatches, true, `${result.name}: matched tag content changed`);
    assert.ok(result.elapsedMs < 1500, `${result.name}: ${result.elapsedMs.toFixed(1)} ms exceeded 1,500 ms`);
  }
  console.log(`Browser proof passed: ${results.map(({ name, elapsedMs }) => `${name} ${elapsedMs.toFixed(1)} ms`).join("; ")}`);
  console.log(captureScreenshot ? "Screenshot: tagged-text-performance.png" : "Screenshot skipped by --no-screenshot");
} finally {
  await browser?.close();
}
