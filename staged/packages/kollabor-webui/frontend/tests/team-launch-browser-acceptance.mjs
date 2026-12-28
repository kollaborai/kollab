import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { preview } from "vite";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "..");
const sourceTeam = {
  name: "test-team",
  description: "Team launcher browser acceptance fixture",
  roster: "test",
  lead: "alice",
  source: "project",
  path: "/learn-demo/.kollab/teams/test-team.json",
  members: [
    member("alice", "Alice", null, "Lead"),
    member("bob", "Cloud & Infrastructure Security Engineer", "alice", "Security Engineer"),
    member("carol", "Carol", "bob", "Worker"),
  ],
};
const destinationTeam = {
  ...sourceTeam,
  path: "/other-demo/.kollab/teams/test-team.json",
  members: [
    member("alice", "Alice", null, "Lead"),
    member("carol", "Carol", "alice", "Coordinator"),
    member("dana", "Dana", "carol", "Worker"),
  ],
};
const profiles = {
  active: "default",
  providers: [],
  profiles: [{
    name: "default",
    provider: "openai_responses",
    model: "gpt-6-luna",
    base_url: "https://api.example.invalid/v1",
    reasoning_effort: "max",
  }],
};
// Profiles as Settings > Providers lists them (#2339): the launch pickers offer these names.
const loadouts = {
  loadouts: [
    { name: "Luna Max", provider_profile: "default", model: "gpt-6-luna", effort: "max" },
    { name: "Luna Fast", provider_profile: "default", model: "gpt-6-luna", effort: "low" },
  ],
  count: 2,
};
const localCoder = {
  name: "local-coder",
  identity: "local-coder",
  roster: "test",
  display_name: "Local Coder",
  avatar: { kind: "gem" },
  color: [36, 117, 190],
  agent: "coder",
  agent_type: "coder",
  profile: "default",
  available: true,
  active: false,
  pool: true,
};
const mockRequests = [];
let launchPayload = null;

function member(name, displayName, reportsTo, role) {
  return {
    persona: {
      name,
      identity: name,
      roster: "test",
      display_name: displayName,
      avatar: { kind: "gem" },
      color: [36, 117, 190],
      caste: role.toLowerCase(),
      role,
      agent: "coder",
      agent_type: "coder",
      profile: "default",
      available: true,
      active: false,
      pool: true,
      prompt: "",
      skills: [],
      personality: "",
    },
    role,
    agent: "coder",
    profile: "default",
    prompt: `${role} seat prompt`,
    reports_to: reportsTo,
  };
}

async function json(route, body, status = 200) {
  return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

async function respond(route) {
  const request = route.request();
  const url = new URL(request.url());
  const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
  const method = request.method();
  mockRequests.push({ method, endpoint, query: url.search });

  if (endpoint === "/teams" && method === "GET") {
    const team = url.searchParams.get("workspace") === "/other-demo" ? destinationTeam : sourceTeam;
    return json(route, { teams: [team], problems: [] });
  }
  if (endpoint === "/teams/test-team/launch" && method === "POST") {
    launchPayload = request.postDataJSON();
    return json(route, {
      team: "test-team",
      workspace: "/other-demo",
      started: ["alice", "carol", "dana"],
      skipped: [],
      failed: [],
      excluded: [],
      notes: [],
      sessions: [],
    });
  }
  if (endpoint === "/sessions" && method === "GET") {
    return json(route, {
      sessions: [],
      network: { device: "team-smoke", folder: "/learn-demo", live: false, remote: [], contacts: [], networks: [] },
      offline: [],
      hidden: [],
    });
  }
  if (endpoint === "/profiles") return json(route, profiles);
  if (endpoint === "/loadouts") return json(route, loadouts);
  if (endpoint === "/rosters") {
    return json(route, { workspace: "/learn-demo", default: "test", rosters: [], problems: [] });
  }
  if (endpoint === "/agents/bundles") return json(route, { bundles: [{ name: "coder", agent_type: "coder" }] });
  if (endpoint.startsWith("/agents")) {
    return json(route, { agents: [localCoder], live: [], active: [], available: ["local-coder"] });
  }
  if (endpoint === "/workspaces") {
    return json(route, {
      home: { path: "/learn-demo", name: "Learn demo", live: false },
      recent: [{ path: "/other-demo", name: "Other demo", live: false }],
    });
  }
  if (endpoint === "/workspaces/browse") {
    const folder = url.searchParams.get("path") || "/learn-demo";
    return json(route, { path: folder, name: folder === "/other-demo" ? "Other demo" : "Learn demo", parent: null, dirs: [] });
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

async function main() {
  const builtIndex = path.join(frontendRoot, "dist", "index.html");
  if (!existsSync(builtIndex)) {
    throw new Error("Built frontend is missing; run `npm run build` before this acceptance test.");
  }

  const server = await preview({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    preview: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  let browser;
  let context;
  try {
    const address = server.httpServer.address();
    if (!address || typeof address === "string") throw new Error("Vite preview did not expose a local listener.");
    const baseUrl = `http://127.0.0.1:${address.port}`;
    browser = await chromium.launch({
      headless: true,
      ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
      args: process.platform === "linux" ? ["--no-sandbox"] : [],
    });
    context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
    });
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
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
    await page.getByTestId("new-session-options").click();
    await page.getByRole("button", { name: "Launch a Team", exact: true }).click();
    const teamCard = page.locator('section[aria-label="Test Team"]');
    try {
      await teamCard.waitFor({ state: "visible", timeout: 10000 });
    } catch (error) {
      console.error("Browser page text after team listing:", await page.locator("body").innerText());
      console.error("Mocked engine requests:", JSON.stringify(mockRequests, null, 2));
      throw error;
    }
    await page.setViewportSize({ width: 390, height: 844 });
    const role = teamCard.locator("li button .text-sm.font-medium").nth(1);
    await role.waitFor({ state: "visible" });
    assert.equal(await role.innerText(), "Cloud & Infrastructure Security Engineer");
    const assertLabelFits = async () => assert.equal(
      await role.evaluate((node) => node.scrollWidth <= node.clientWidth),
      true,
      "the full team role must be visible without horizontal clipping",
    );
    await assertLabelFits();
    const proofOutput = process.env.KOLLAB_PROOF_OUTPUT_DIR || "/tmp/kollab-issue-1134";
    mkdirSync(proofOutput, { recursive: true });
    await page.evaluate(() => document.documentElement.classList.add("dark"));
    await assertLabelFits();
    await page.screenshot({ path: path.join(proofOutput, "teams-long-phone-dark.png"), fullPage: true });
    await page.evaluate(() => document.documentElement.classList.remove("dark"));
    await page.screenshot({ path: path.join(proofOutput, "teams-long-phone-light.png"), fullPage: true });
    await page.setViewportSize({ width: 820, height: 900 });
    await assertLabelFits();
    await page.setViewportSize({ width: 390, height: 844 });
    await teamCard.getByRole("button", { name: "Configure & Launch", exact: true }).click();
    await page.getByRole("heading", { name: "Launch Test Team", exact: true }).waitFor({ state: "visible" });

    const longLabel = "Cloud & Infrastructure Security Engineer";
    const treePreview = page.locator('section[aria-labelledby="team-launch-preview-heading"]');
    const leadRow = treePreview.locator("li").filter({ hasText: "Alice" });
    assert.equal(
      (await leadRow.innerText()).replace(/\s+/g, " ").trim(),
      "Alice · Lead",
      "the lead marker must not repeat a Lead role",
    );
    await page.screenshot({
      path: path.join(proofOutput, "team-launch-reporting-tree-lead.png"),
      fullPage: true,
    });
    await page.getByRole("checkbox", { name: `Include ${longLabel}`, exact: true }).uncheck();
    await treePreview.getByText(`Not selected: ${longLabel}`, { exact: true }).waitFor({ state: "visible" });
    const carolRow = treePreview.locator("li").filter({ hasText: "Carol" });
    assert.equal(await carolRow.evaluate((node) => node.style.paddingLeft), "1.25rem");

    const assertFocusShade = async (control) => {
      await control.focus();
      await page.keyboard.press("Tab");
      await page.keyboard.press("Shift+Tab");
      const focus = await control.evaluate((node) => {
        const style = getComputedStyle(node);
        return { visible: node.matches(":focus-visible"), shadow: style.boxShadow, outline: style.outlineStyle };
      });
      assert.equal(focus.visible, true);
      assert.match(focus.shadow, /inset/, "keyboard focus uses surface shading");
      assert.equal(focus.outline, "none", "keyboard focus has no outline");
    };
    await assertFocusShade(page.locator("#team-launch-folder"));
    await page.keyboard.press("Enter");
    await assertFocusShade(page.getByRole("textbox", { name: "Folder path" }));
    await page.getByRole("button", { name: /Other demo/ }).click();
    // The folder menu keeps the keyboard until it has faded out.
    await page.getByRole("textbox", { name: "Folder path" }).waitFor({ state: "detached" });
    await assertFocusShade(page.locator("#team-launch-profile"));
    const launchButton = page.getByRole("button", { name: "Launch Team", exact: true });
    for (const theme of ["light", "dark"]) {
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await assertFocusShade(launchButton);
      await page.emulateMedia({ forcedColors: "active" });
      const forcedFocus = await launchButton.evaluate((node) => {
        const style = getComputedStyle(node);
        return { background: style.backgroundColor, color: style.color, adjustment: style.forcedColorAdjust };
      });
      assert.equal(forcedFocus.adjustment, "none", `forced colors preserve focus contrast in ${theme} theme`);
      assert.notEqual(forcedFocus.background, "rgba(0, 0, 0, 0)");
      assert.notEqual(forcedFocus.color, "rgba(0, 0, 0, 0)");
      await page.emulateMedia({ forcedColors: "none" });
    }
    await page.evaluate(() => document.documentElement.classList.remove("dark"));
    await page.getByRole("checkbox", { name: "Include Dana", exact: true }).waitFor({ state: "visible" });
    assert.equal(await page.getByRole("checkbox", { name: `Include ${longLabel}`, exact: true }).count(), 0);

    // #2339: the Profile pickers list Profiles; a member's saved value that is not one stays selected.
    const optionTexts = async () => (await page.getByRole("option").allInnerTexts()).map((text) => text.trim());
    const teamProfile = page.locator("#team-launch-profile");
    const carolProfile = page.getByRole("combobox", { name: "Profile for Carol", exact: true });
    for (const width of [1280, 820, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      for (const theme of ["dark", "light"]) {
        await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
        assert.equal(
          await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
          true,
          `no horizontal overflow at ${width}px ${theme}`,
        );
        if (width === 390) {
          // On a phone the agent type sits under the member's name, before the Profile label and select.
          const top = async (locator) => (await locator.boundingBox()).y;
          const carolType = carolProfile.locator("xpath=..").getByText("Coder", { exact: true });
          assert.ok(await top(carolType) < await top(carolProfile), `Carol's agent type comes before her Profile at ${width}px`);
        }
        if (width !== 390) {
          // Member cells follow the column headers: Agent Type, Profile, then Folder, and the Profile fits.
          const left = async (locator) => (await locator.boundingBox()).x;
          const carolFolder = page.getByRole("button", { name: "Folder for Carol", exact: true });
          assert.ok(await left(carolProfile) < await left(carolFolder), `Carol's Profile comes before her Folder at ${width}px`);
          assert.equal(
            await carolProfile.locator("span").first().evaluate((node) => node.scrollWidth <= node.clientWidth),
            true,
            `Carol's Profile is not cut off at ${width}px`,
          );
        }
        await teamProfile.click();
        await page.getByRole("listbox").waitFor({ state: "visible" });
        assert.deepEqual(await optionTexts(), ["Use each member's profile", "Luna Max", "Luna Fast"]);
        await page.screenshot({ path: path.join(proofOutput, `team-profile-2339-${width}-${theme}.png`) });
        await page.keyboard.press("Escape");
        await page.getByRole("listbox").waitFor({ state: "hidden" });
        await carolProfile.scrollIntoViewIfNeeded();
        await carolProfile.click();
        await page.getByRole("listbox").waitFor({ state: "visible" });
        assert.deepEqual(await optionTexts(), ["default · Saved", "Luna Max", "Luna Fast"]);
        await page.screenshot({ path: path.join(proofOutput, `member-profile-2339-${width}-${theme}.png`) });
        await page.keyboard.press("Escape");
        await page.getByRole("listbox").waitFor({ state: "hidden" });
      }
    }
    assert.equal(await carolProfile.innerText(), "default · Saved");
    await carolProfile.click();
    await page.getByRole("option", { name: "Luna Fast", exact: true }).click();
    assert.equal(await carolProfile.innerText(), "Luna Fast");

    const mission = "Ship the team-launch browser smoke";
    await page.getByLabel("Mission", { exact: true }).fill(mission);
    const launchResponsePromise = page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.pathname.replace(/^\/api(?=\/)/, "") === "/teams/test-team/launch"
        && response.request().method() === "POST";
    }, { timeout: 15000 });
    await page.getByRole("button", { name: "Launch Team", exact: true }).click();
    const launchResponse = await launchResponsePromise;
    assert.equal(launchResponse.status(), 200);
    const payload = launchResponse.request().postDataJSON();
    assert.deepEqual(payload, {
      workspace: "/other-demo",
      members: ["alice", "carol", "dana"],
      lead: "alice",
      mission,
      member_profiles: { carol: "Luna Fast" },
      member_folders: {},
    });
    await page.getByRole("status").waitFor({ state: "visible" });
    assert.deepEqual(pageErrors, [], "browser reported runtime errors");
    console.log(`Team launch browser acceptance passed against built preview ${baseUrl}.`);
    console.log(`Verified exclusion/re-parenting, destination-folder lookup, and payload ${JSON.stringify(launchPayload)}.`);
  } finally {
    await context?.close();
    await browser?.close();
    await new Promise((resolve, reject) => server.httpServer.close((error) => error ? reject(error) : resolve()));
  }
}

main().catch((error) => {
  console.error(error?.stack ?? error);
  process.exitCode = 1;
});
