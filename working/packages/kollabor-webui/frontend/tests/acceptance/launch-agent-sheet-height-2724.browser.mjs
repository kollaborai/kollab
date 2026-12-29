// Browser proof for #2724. Run after `npm run build` from the frontend directory.
//   CHROME_PATH=/usr/bin/chromium KOLLAB_PROOF_OUTPUT_DIR=<dir> node tests/acceptance/launch-agent-sheet-height-2724.browser.mjs
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { preview } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const outputDir = process.env.KOLLAB_PROOF_OUTPUT_DIR;
const persona = {
  name: "alice", roster: "test", display_name: "Alice", avatar: { kind: "gem" }, color: [36, 117, 190],
  agent: "coder", role: "Lead", personality: "", skills: [], profile: "default", prompt: "", caste: "lead", role_aliases: [],
};
const team = {
  name: "test-team", description: "Launch two agents together", roster: "test", lead: "alice", source: "project",
  path: "/learn-demo/.kollab/teams/test-team.json",
  members: [
    { persona, role: "Lead", agent: "coder", profile: "default", prompt: "", reports_to: null },
    { persona: { ...persona, name: "carol", display_name: "Carol" }, role: "Worker", agent: "coder", profile: "default", prompt: "", reports_to: "alice" },
  ],
};

async function respond(route) {
  const request = route.request();
  const url = new URL(request.url());
  const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
  if (endpoint === "/rosters") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ workspace: "/learn-demo", default: "test", rosters: [{ name: "test", display_name: "Test Roster", description: "", avatar: { kind: "gem" }, source: "project", path: "/test.json", personas: [persona] }], problems: [] }) });
  if (endpoint === "/teams") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ teams: [team], problems: [] }) });
  if (endpoint === "/loadouts") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ loadouts: [], count: 0 }) });
  if (endpoint === "/profiles") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ active: "default", providers: [], profiles: [{ name: "default", provider: "openai_responses", model: "gpt-6" }] }) });
  if (endpoint === "/workspaces") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ home: { path: "/learn-demo", name: "Learn demo", live: false }, recent: [] }) });
  if (endpoint === "/workspaces/browse") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ path: url.searchParams.get("path") || "/learn-demo", name: "Learn demo", parent: null, dirs: [] }) });
  if (endpoint.endsWith("/events")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "" });
  if (endpoint.endsWith("/history")) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ history: [], start_index: 0, end_index: 0, has_more_older: false, older_cursor: null, has_more_newer: false, newer_cursor: null, source: "mirror", stale: false, last_turn_error: null }) });
  return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({}) });
}

async function measure(page) {
  const dialog = page.locator('[data-slot="dialog-content"]');
  const hint = page.getByText("Pick any Profile. Default starts it on the Profile marked Default in Settings › Providers.", { exact: true });
  const footer = page.getByRole("button", { name: "Launch Agent", exact: true });
  return page.evaluate(({ dialogNode, hintNode, footerNode }) => {
    const rect = (element) => element.getBoundingClientRect();
    return { height: rect(dialogNode).height, gap: rect(footerNode).top - rect(hintNode).bottom, viewportHeight: innerHeight };
  }, { dialogNode: await dialog.elementHandle(), hintNode: await hint.elementHandle(), footerNode: await footer.elementHandle() });
}

async function main() {
  if (outputDir) mkdirSync(outputDir, { recursive: true });
  const server = await preview({ root: frontendRoot, configFile: path.join(frontendRoot, "vite.config.ts"), preview: { host: "127.0.0.1", port: 0, strictPort: false } });
  const browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: process.platform === "linux" ? ["--no-sandbox"] : [] });
  try {
    const address = server.httpServer.address();
    if (!address || typeof address === "string") throw new Error("Vite preview did not expose a local listener.");
    for (const width of [1280, 820, 390]) {
      const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
      await context.addInitScript(() => {
        localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
        localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
      });
      const page = await context.newPage();
      await page.route("**/*", async (route) => {
        const url = new URL(route.request().url());
        const isEngine = url.port === "7433" || url.port === "8080";
        const isSameOriginFetch = url.origin === `http://127.0.0.1:${address.port}` && ["fetch", "xhr"].includes(route.request().resourceType());
        if (isEngine || isSameOriginFetch) return respond(route);
        if (url.origin === `http://127.0.0.1:${address.port}`) return route.continue();
        return route.abort();
      });
      await page.goto(`http://127.0.0.1:${address.port}`, { waitUntil: "domcontentloaded" });
      await page.getByRole("button", { name: "Agents", exact: true }).click();
      await page.getByRole("button", { name: "Launch", exact: true }).click();
      await page.getByRole("heading", { name: "Launch Alice", exact: true }).waitFor();
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const single = await measure(page);
      if (width === 390) assert.ok(single.height >= 600, `single-agent sheet keeps its existing full-height layout at 390px: ${JSON.stringify(single)}`);
      else {
        assert.ok(single.height < 500, `single-agent sheet hugs its content at ${width}px: ${JSON.stringify(single)}`);
        assert.ok(single.gap < 48, `footer sits under the Profile hint at ${width}px: ${JSON.stringify(single)}`);
      }
      if (outputDir) await page.screenshot({ path: path.join(outputDir, `launch-agent-sheet-height-2724-single-${width}.png`) });
      if (width === 390) {
        console.log(`PASS 390px: single-agent ${single.height}px; phone-height layout retained`);
        await context.close();
        continue;
      }
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.goto(`http://127.0.0.1:${address.port}`, { waitUntil: "domcontentloaded" });
      await page.getByTestId("new-session-options").click();
      await page.getByRole("button", { name: "Launch a Team", exact: true }).click();
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.getByRole("button", { name: "Configure & Launch", exact: true }).click();
      await page.getByRole("heading", { name: "Launch Test Team", exact: true }).waitFor();
      const teamHeight = await page.locator('[data-slot="dialog-content"]').evaluate((node) => node.getBoundingClientRect().height);
      assert.ok(teamHeight > 500, `team sheet retains its roomy layout at ${width}px: ${teamHeight}px`);
      if (outputDir) await page.screenshot({ path: path.join(outputDir, `launch-agent-sheet-height-2724-team-${width}.png`) });
      console.log(`PASS ${width}px: single-agent ${single.height}px, footer gap ${single.gap}px; team ${teamHeight}px`);
      await context.close();
    }
  } finally {
    await browser.close();
    await new Promise((resolve, reject) => server.httpServer.close((error) => error ? reject(error) : resolve()));
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
