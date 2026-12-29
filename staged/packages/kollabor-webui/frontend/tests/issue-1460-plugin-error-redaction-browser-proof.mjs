// Browser proof for #1460: a mixed-case 19-character ghp_ token reaches the browser console as [redacted],
// and an identical 19-character lookalike is left unchanged.
//
// Switches:
//   node tests/issue-1460-plugin-error-redaction-browser-proof.mjs [output-folder]
//     output-folder  where the artifacts go (default: <tmpdir>/kollab-issue-1460-plugin-error-redaction)
//   CHROME_PATH=/path/to/chromium  optional; without it Playwright's registry install is used
//
// Artifacts: issue-1460-plugin-error-redaction.png (the fixture table), console.txt (every console.error line),
// result.json (each case's input, browser output and console line). Tokens are synthetic and built at runtime.
// Starts an in-process Vite dev server on an ephemeral port and serves
// tests/acceptance/issue-1460-plugin-error-redaction.html.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, openVite, until } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-1460-plugin-error-redaction"));
const cases = [
  { label: "mixed-case-19-upper-tail", token: `ghp_${"A".repeat(18)}a`, redacted: true },
  { label: "mixed-case-19-lower-tail", token: `ghp_${"a".repeat(18)}A`, redacted: true },
  { label: "identical-19-lookalike", token: `ghp_${"A".repeat(19)}`, redacted: false },
  { label: "identical-20-suffix", token: `ghp_${"A".repeat(20)}`, redacted: true },
];

await fs.mkdir(outputDir, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 900, height: 320 }, deviceScaleFactor: 1 });
  const consoleErrors = [];
  const pageErrors = [];
  page.on("console", (message) => {
    if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => pageErrors.push(String(error)));
  await page.addInitScript((inputs) => {
    window.__issue1460Inputs = inputs;
  }, cases.map(({ label, token }) => ({ label, token })));

  await page.goto(`${baseUrl}/tests/acceptance/issue-1460-plugin-error-redaction.html`);
  await page.waitForFunction(() => document.body.dataset.staged === "true", null, { timeout: 30_000 });
  await until(
    () => cases.every(({ label }) => consoleErrors.some((line) => line.includes(label))),
    "the fixture did not log a console.error line for every case",
    10_000,
  );
  const rows = await page.evaluate(() => window.__issue1460Rows);
  const result = cases.map((testCase, index) => ({
    ...testCase,
    output: rows[index]?.output ?? null,
    consoleLine: consoleErrors.find((line) => line.includes(testCase.label)) ?? null,
  }));

  await fs.writeFile(path.join(outputDir, "console.txt"), `${consoleErrors.join("\n")}\n`);
  await fs.writeFile(
    path.join(outputDir, "result.json"),
    `${JSON.stringify({ issue: 1460, pageErrors, cases: result }, null, 2)}\n`,
  );
  await page.locator("table").screenshot({ path: path.join(outputDir, "issue-1460-plugin-error-redaction.png") });

  assert.deepEqual(pageErrors, [], "the fixture page threw");
  for (const item of result) {
    assert.ok(item.consoleLine, `${item.label}: no console.error line was captured`);
    if (item.redacted) {
      assert.equal(item.output, "[redacted]", `${item.label}: browser output must be [redacted]`);
      assert.match(item.consoleLine, /\[redacted\]/, `${item.label}: console line must carry [redacted]`);
      assert.ok(!item.consoleLine.includes(item.token), `${item.label}: console line leaked the token`);
    } else {
      assert.equal(item.output, item.token, `${item.label}: identical lookalike must stay unredacted`);
      assert.ok(item.consoleLine.includes(item.token), `${item.label}: lookalike must stay in the console line`);
    }
  }
  console.log(`PASS: #1460 mixed-case GitHub tokens render as [redacted] in the browser console (${outputDir})`);
} finally {
  if (browser) await browser.close();
  await server.close();
}
