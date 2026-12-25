// #2572 browser acceptance against the built app: Agents library -> Launch -> Launch sheet -> POST /sessions.
// Run from packages/kollabor-webui/frontend after `npm run build`:
//   CHROME_PATH=/usr/bin/chromium KOLLAB_PROOF_OUTPUT_DIR=<dir> node tests/acceptance/launch-agent-profile-2572.browser.mjs
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { preview } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const proofOutput = process.env.KOLLAB_PROOF_OUTPUT_DIR || "";

const persona = (name, displayName, role) => ({
  name, identity: name, roster: "test", display_name: displayName, avatar: { kind: "gem" }, color: [36, 117, 190],
  caste: role.toLowerCase(), role, agent: "coder", agent_type: "coder", profile: "default",
  available: true, active: false, pool: true, prompt: "", skills: [], personality: "",
});
const team = {
  name: "test-team", description: "Launch one agent fixture", roster: "test", lead: "alice", source: "project",
  path: "/learn-demo/.kollab/teams/test-team.json",
  members: [
    { persona: persona("alice", "Alice", "Lead"), role: "Lead", agent: "coder", profile: "default", prompt: "", reports_to: null },
    { persona: persona("carol", "Carol", "Worker"), role: "Worker", agent: "coder", profile: "default", prompt: "", reports_to: "alice" },
  ],
};
const loadouts = {
  loadouts: [
    { name: "Opus Max", provider_profile: "Anthropic API", model: "claude-opus-5-5", effort: "max" },
    { name: "Sonnet Fast", provider_profile: "OpenAI", model: "gpt-6", effort: "low" },
  ],
  count: 2,
};
const sessionPosts = [];

async function json(route, body, status = 200) {
  return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

async function respond(route) {
  const request = route.request();
  const url = new URL(request.url());
  const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
  const method = request.method();
  if (endpoint === "/sessions" && method === "POST") {
    sessionPosts.push(request.postDataJSON());
    return json(route, { session_id: `launched-${sessionPosts.length}`, profile: "default", workspace: "/learn-demo" });
  }
  if (endpoint === "/sessions" && method === "GET") {
    return json(route, {
      sessions: [], offline: [], hidden: [],
      network: { device: "launch-smoke", folder: "/learn-demo", live: false, remote: [], contacts: [], networks: [] },
    });
  }
  if (endpoint === "/teams" && method === "GET") return json(route, { teams: [team], problems: [] });
  if (endpoint === "/loadouts") return json(route, loadouts);
  if (endpoint === "/profiles") {
    return json(route, { active: "default", providers: [], profiles: [{ name: "default", provider: "openai_responses", model: "gpt-6" }] });
  }
  if (endpoint === "/rosters") return json(route, { workspace: "/learn-demo", default: "test", rosters: [], problems: [] });
  if (endpoint === "/agents/bundles") return json(route, { bundles: [{ name: "coder", agent_type: "coder" }] });
  if (endpoint.startsWith("/agents")) return json(route, { agents: [], live: [], active: [], available: [] });
  if (endpoint === "/workspaces") {
    return json(route, { home: { path: "/learn-demo", name: "Learn demo", live: false }, recent: [] });
  }
  if (endpoint === "/workspaces/browse") {
    return json(route, { path: url.searchParams.get("path") || "/learn-demo", name: "Learn demo", parent: null, dirs: [] });
  }
  if (endpoint.endsWith("/history")) {
    return json(route, {
      history: [], start_index: 0, end_index: 0, has_more_older: false, older_cursor: null,
      has_more_newer: false, newer_cursor: null, source: "mirror", stale: false, last_turn_error: null,
    });
  }
  if (endpoint.endsWith("/permissions")) return json(route, { pending_prompts: [], approval_mode: "trust_all" });
  if (endpoint.endsWith("/events")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "" });
  return json(route, {});
}

async function openPage(browser, baseUrl, width, theme) {
  // The sidebar holds New Session only at desktop width: open the library there, then resize.
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
  });
  const page = await context.newPage();
  page.errors = [];
  page.on("pageerror", (error) => page.errors.push(error.message));
  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const isEngine = url.port === "7433" || url.port === "8080";
    const isSameOriginFetch = url.origin === baseUrl && ["fetch", "xhr"].includes(request.resourceType());
    if (isEngine || isSameOriginFetch) return respond(route);
    if (url.origin === baseUrl) return route.continue();
    return route.abort();
  });
  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
  await page.getByTestId("new-session-options").click();
  await page.getByRole("button", { name: "Launch a Team", exact: true }).click();
  const teamCard = page.locator('section[aria-label="Test Team"]');
  await teamCard.waitFor({ state: "visible", timeout: 10000 });
  await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
  await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
  return { context, page, teamCard };
}

async function settle(page, width, theme, what) {
  await page.evaluate(() => document.getAnimations().forEach((animation) => animation.finish()));
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    true,
    `${what}: no horizontal overflow at ${width}px ${theme}`,
  );
}

async function shot(page, name) {
  if (proofOutput) await page.screenshot({ path: path.join(proofOutput, `launch-agent-2572-${name}.png`) });
}

async function openSheet(page, teamCard) {
  await teamCard.getByRole("button", { name: "Launch", exact: true }).first().click();
  await page.getByRole("heading", { name: "Launch Alice", exact: true }).waitFor({ state: "visible" });
  assert.equal(await page.getByText("Lead · Coder type", { exact: true }).count(), 1);
}

async function main() {
  if (!existsSync(path.join(frontendRoot, "dist", "index.html"))) {
    throw new Error("Built frontend is missing; run `npm run build` before this acceptance test.");
  }
  if (proofOutput) mkdirSync(proofOutput, { recursive: true });
  const server = await preview({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    preview: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  try {
    const address = server.httpServer.address();
    if (!address || typeof address === "string") throw new Error("Vite preview did not expose a local listener.");
    const baseUrl = `http://127.0.0.1:${address.port}`;

    for (const width of [1280, 820, 390]) {
      for (const theme of ["dark", "light"]) {
        const { context, page, teamCard } = await openPage(browser, baseUrl, width, theme);
        assert.equal(await teamCard.getByRole("button", { name: "Launch", exact: true }).count(), 2, "one Launch per member");
        await settle(page, width, theme, "library");
        await shot(page, `library-${width}-${theme}`);

        await openSheet(page, teamCard);
        const profile = page.locator("#agent-launch-profile");
        await profile.click();
        await page.getByRole("option", { name: /Opus Max/ }).click();
        await settle(page, width, theme, "sheet");
        await shot(page, `sheet-${width}-${theme}`);

        await profile.click();
        await page.getByRole("listbox").waitFor({ state: "visible" });
        assert.deepEqual(
          (await page.getByRole("option").allInnerTexts()).map((text) => text.trim().split("\n").map((line) => line.trim())),
          [["Default"], ["Opus Max", "Anthropic API · claude-opus-5-5 · Max"], ["Sonnet Fast", "OpenAI · gpt-6 · Low"]],
        );
        await settle(page, width, theme, "options");
        await shot(page, `options-${width}-${theme}`);
        assert.deepEqual(page.errors, [], `page errors at ${width}px ${theme}`);
        await context.close();
      }
    }

    // Launch Agent sends the chosen Profile or explicit Default selection, plus folder.
    for (const choice of ["Opus Max", "Default"]) {
      const { context, page, teamCard } = await openPage(browser, baseUrl, 1280, "dark");
      await openSheet(page, teamCard);
      if (choice !== "Default") {
        await page.locator("#agent-launch-profile").click();
        await page.getByRole("option", { name: new RegExp(choice) }).click();
      }
      const before = sessionPosts.length;
      await page.getByRole("button", { name: "Launch Agent", exact: true }).click();
      await page.waitForFunction(() => !document.querySelector("[data-launch-agent-sheet]"), null, { timeout: 10000 });
      assert.equal(sessionPosts.length, before + 1, `${choice}: one POST /sessions`);
      const body = sessionPosts.at(-1);
      assert.equal(body.workspace, "/learn-demo", `${choice}: folder`);
      assert.equal(body.agent, "coder");
      if (choice === "Default") {
        assert.equal("profile" in body, false, "Default does not name an agent Profile");
        assert.equal(body.use_default_profile, true, "Default selects the Default job");
      } else assert.equal(body.profile, choice);
      assert.deepEqual(page.errors, [], `page errors after launching with ${choice}`);
      await context.close();
    }
    console.log(`Launch Agent browser acceptance passed against the built app; payloads ${JSON.stringify(sessionPosts)}.`);
  } finally {
    await browser.close();
    await new Promise((resolve) => server.httpServer.close(resolve));
  }
}

main().catch((error) => {
  console.error(error?.stack ?? error);
  process.exitCode = 1;
});
