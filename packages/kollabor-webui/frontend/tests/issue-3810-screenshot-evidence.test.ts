import { afterAll, beforeAll, expect, test } from "vitest";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
let temp: string;
let loader: string;

beforeAll(() => {
  temp = mkdtempSync(path.join(os.tmpdir(), "issue-3810-"));
  loader = path.join(temp, "loader.mjs");
  writeFileSync(loader, `
export async function load(url, context, nextLoad) {
  if (url.endsWith('/vite/dist/node/index.js')) return { format: 'module', shortCircuit: true, source: \`
    export async function createServer() { return { listen: async () => {}, httpServer: { address: () => ({ port: 12345 }) }, close: async () => {} }; }
  \` };
  if (url.endsWith('/tests/learn-browser-acceptance.mjs')) return { format: 'module', shortCircuit: true, source: \`
    export async function launchAcceptanceBrowser() {
      return { close: async () => {}, newPage: async () => ({
        on() {}, goto: async () => {}, waitForFunction: async () => {},
        evaluate: async () => ({ openTagCount: process.env.FAIL_ASSERTION ? 1 : 200000, closeTagCount: 1, inputLength: 600004, partCount: 2, unmatchedPrefixLength: 599997, finalTag: { name: 'x', content: '' }, elapsedMs: 10 }),
        locator: (selector) => ({ textContent: async () => selector === '#result p' ? 'Tag content: empty (0 characters)' : 'Matched <x> tag' }),
        screenshot: async () => { if (process.env.FAIL_SCREENSHOT) throw new Error('Unable to capture screenshot'); },
      }) };
    }
  \` };
  return nextLoad(url, context);
}
`);
});
afterAll(() => rmSync(temp, { recursive: true, force: true }));

function runSuite(name: string, env: Record<string, string> = {}) {
  const output = path.join(temp, name);
  const run = spawnSync(process.execPath, ["--no-warnings", "--experimental-loader", loader,
    "tests/acceptance/issue-2010-tagged-text-performance.browser.mjs", output],
  { cwd: root, encoding: "utf8", env: { ...process.env, ...env } });
  return { ...run, output };
}

test("missing evidence does not fail a passing suite and is recorded", () => {
  const run = runSuite("missing", { FAIL_SCREENSHOT: "1" });
  expect(run.status, run.stderr).toBe(0);
  expect(run.stdout).toMatch(/screenshot.*(missing|failed|unavailable)/i);
  const result = JSON.parse(readFileSync(path.join(run.output, "result.json"), "utf8"));
  expect(result.screenshot).toBeNull();
  expect(result.screenshotError).toMatch(/Unable to capture screenshot/);
});

test("an assertion failure still fails the suite", () => {
  const run = runSuite("assertion", { FAIL_ASSERTION: "1", FAIL_SCREENSHOT: "1" });
  expect(run.status).not.toBe(0);
  expect(run.stderr).toMatch(/1 !== 200000/);
});

test("a successful screenshot is recorded", () => {
  const run = runSuite("success");
  expect(run.status, run.stderr).toBe(0);
  const result = JSON.parse(readFileSync(path.join(run.output, "result.json"), "utf8"));
  expect(result.screenshot).toBe("issue-2010-tagged-text-performance.png");
});
