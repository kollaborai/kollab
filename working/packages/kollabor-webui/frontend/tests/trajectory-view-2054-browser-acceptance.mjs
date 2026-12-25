import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = path.resolve(
  process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR ?? path.join(os.tmpdir(), "trajectory-view-2054-proof"),
);
const screenshotPath = path.join(outputDir, "trajectory-records-pagination-refresh.png");

function historyMessage(index) {
  const timestamp = new Date(Date.UTC(2026, 11, 1, 0, 0, index)).toISOString();
  if (index === 55) {
    return {
      role: "tool",
      content: "Browser proof result: 42",
      timestamp,
      metadata: { tool_call_id: "proof-tool-55", tool_name: "terminal", is_error: false, success: true },
    };
  }
  return { role: "user", content: `History row ${String(index).padStart(2, "0")}`, timestamp };
}

function historyPage(start, end, olderCursor = null) {
  return {
    history: Array.from({ length: end - start }, (_, offset) => historyMessage(start + offset)),
    start_index: start,
    end_index: end,
    has_more_older: olderCursor !== null,
    older_cursor: olderCursor,
    has_more_newer: false,
    newer_cursor: null,
  };
}

const fixture = {
  initial: historyPage(10, 60, "cursor-before-10"),
  earlier: historyPage(0, 15),
  refreshed: historyPage(15, 65, "cursor-before-15"),
};

await mkdir(outputDir, { recursive: true });
const viteCacheRoot = await mkdtemp(path.join(os.tmpdir(), "trajectory-view-2054-vite-"));
let server;
let browser;
try {
  const vite = await openVite({
    cacheDir: path.join(viteCacheRoot, "cache"),
    configLoader: "runner",
    optimizeDeps: { entries: ["tests/trajectory-view-2054-browser-fixture.tsx"] },
  });
  server = vite.server;
  const { baseUrl } = vite;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.addInitScript((pages) => {
    window.__trajectory2054Proof = { ...pages, calls: [], turnCompletions: 0, streamCalls: 0 };
  }, fixture);
  await page.route("**/trajectory-view-2054-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><html lang="en"><head><meta charset="UTF-8"><title>Records browser proof</title></head><body><div id="root"></div><script type="module" src="/tests/trajectory-view-2054-browser-fixture.tsx"></script></body></html>',
  }));
  // A cold Vite module graph can outlast Playwright's default navigation load timeout.
  await page.goto(`${baseUrl}/trajectory-view-2054-proof.html`, { waitUntil: "commit" });
  await page.getByTestId("trajectory-view").waitFor({ timeout: 90_000 });
  await page.getByText("50 of 50 records").waitFor();
  const loadEarlier = page.getByRole("button", { name: "Load Earlier" });
  await loadEarlier.click();
  await page.getByText("60 of 60 records").waitFor();

  await page.evaluate(() => window.dispatchEvent(new Event("turn_complete")));
  await page.getByText("65 of 65 records").waitFor();
  const calls = await page.evaluate(() => window.__trajectory2054Proof.calls);
  assert.equal(calls.length, 3, "mount, cursor pagination, and completed-turn refresh each load one page");
  assert.deepEqual(calls.map(({ sessionId, limit, before, toolOutput }) => ({ sessionId, limit, before, toolOutput })), [
    { sessionId: "trajectory-proof-session", limit: 50, before: null, toolOutput: "full" },
    { sessionId: "trajectory-proof-session", limit: 50, before: "cursor-before-10", toolOutput: "full" },
    { sessionId: "trajectory-proof-session", limit: 50, before: null, toolOutput: "full" },
  ]);
  assert.ok(calls.every((call) => call.hasSignal), "each history page load is abortable");
  const recordRows = await page.locator("[data-record-id]").evaluateAll((nodes) =>
    nodes.map((node) => node.textContent ?? ""),
  );
  assert.equal(recordRows.length, 65, "overlapping pages deduplicate and preserve loaded history");
  const expectedRows = Array.from({ length: 65 }, (_, index) =>
    index === 55 ? "Browser proof result: 42" : `History row ${String(index).padStart(2, "0")}`,
  );
  for (const [index, expected] of expectedRows.entries()) {
    assert.ok(recordRows[index].includes(expected), `record ${index} should appear in order: ${expected}`);
  }
  const streamCalls = await page.evaluate(() => window.__trajectory2054Proof.streamCalls);
  assert.equal(streamCalls, 0, "Records does not open a second event stream");

  const search = page.getByRole("textbox", { name: "Search trajectory" });
  await search.fill("Browser proof result: 42");
  const toolRow = page.locator("[data-record-id]").filter({ hasText: "Browser proof result: 42" });
  await toolRow.waitFor();
  assert.equal(await toolRow.count(), 1);
  assert.ok(!(await toolRow.getAttribute("class")).includes("text-destructive"), "successful tool output is not styled as an error");
  await toolRow.click();
  assert.equal(await toolRow.getAttribute("aria-expanded"), "true", "the successful tool record opens in Records");
  const toolbar = await page.getByTestId("trajectory-view").innerText();
  assert.match(toolbar, /1 of 65 records[\s\S]*1 tool/);
  assert.doesNotMatch(toolbar, /\b\d+ errors?\b/i);
  assert.deepEqual(pageErrors, [], "the Records screen renders without browser errors");

  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  console.log(`trajectory-view-2054 browser proof: PASS; screenshot ${screenshotPath}`);
} finally {
  if (browser) await browser.close();
  if (server) await server.close();
  await rm(viteCacheRoot, { recursive: true, force: true });
}
