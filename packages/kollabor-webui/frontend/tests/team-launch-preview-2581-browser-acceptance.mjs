import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { preview } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const longName = "Cloud & Infrastructure Security Engineer";
const longRole = "Principal International Security and Reliability Engineering Lead";
const team = {
  name: "preview-team",
  description: "Phone preview fixture",
  roster: "test",
  lead: "alice",
  source: "project",
  path: "/learn-demo/.kollab/teams/preview-team.json",
  members: [
    member("alice", "Alice", null, "Lead"),
    member("bob", longName, "alice", longRole),
  ],
};

function member(name, displayName, reportsTo, role) {
  const persona = {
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
  };
  return { persona, role, agent: "coder", profile: "default", prompt: "", reports_to: reportsTo };
}

async function respond(route) {
  const url = new URL(route.request().url());
  const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
  requests.push(`${route.request().method()} ${endpoint}`);
  let body = {};
  if (endpoint === "/teams") body = { teams: [team], problems: [] };
  if (endpoint === "/sessions") {
    body = {
      sessions: [],
      network: { device: "team-preview", folder: "/learn-demo", live: false, remote: [], contacts: [], networks: [] },
      offline: [],
      hidden: [],
    };
  }
  if (endpoint === "/profiles") {
    body = {
      active: "default",
      providers: [],
      profiles: [{ name: "default", provider: "openai_responses", model: "test", base_url: "", reasoning_effort: "low" }],
    };
  }
  if (endpoint === "/rosters") body = { workspace: "/learn-demo", default: "test", rosters: [], problems: [] };
  if (endpoint === "/agents/bundles") body = { bundles: [{ name: "coder", agent_type: "coder" }] };
  if (endpoint.startsWith("/agents")) {
    const agents = [{ name: "local-coder", display_name: "Local Coder", agent: "coder", available: true, active: false, pool: true }];
    body = { agents, live: [], active: [], available: ["local-coder"] };
  }
  if (endpoint === "/workspaces/browse") {
    const folder = url.searchParams.get("path") || "/learn-demo";
    body = { path: folder, name: folder.split("/").pop(), parent: "/", dirs: [] };
  }
  if (endpoint === "/workspaces") {
    body = { home: { path: "/learn-demo", name: "Learn demo", live: false }, recent: [{ path: "/other-demo", name: "Other demo", live: false }] };
  }
  if (endpoint.endsWith("/events")) {
    return route.fulfill({ status: 200, contentType: "text/event-stream", body: "" });
  }
  return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
}

const requests = [];

async function main() {
  const server = await preview({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    configLoader: "native",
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
    page.on("pageerror", (error) => console.error(`Browser error: ${error.message}`));
    await page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      const isEngine = url.port === "7433" || url.port === "8080";
      const isSameOriginFetch = url.origin === baseUrl && ["fetch", "xhr"].includes(route.request().resourceType());
      if (isEngine || isSameOriginFetch) return respond(route);
      if (url.origin === baseUrl) return route.continue();
      return route.abort();
    });
    await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    try {
      await page.getByRole("button", { name: "Agents", exact: true }).dispatchEvent("click");
      await page.getByRole("heading", { name: "Agents", exact: true }).waitFor({ state: "visible", timeout: 10000 });
      await page.getByRole("tab", { name: /Teams/ }).dispatchEvent("click");
      await page.locator('section[aria-label="Preview Team"]').waitFor({ state: "visible", timeout: 10000 });
    } catch (error) {
      console.error(`Page text: ${await page.locator("body").innerText()}`);
      console.error(`Mocked requests: ${requests.join(", ")}`);
      throw error;
    }
    if (process.env.KOLLAB_FOLDER_PROOF === "1") {
      const picker = page.locator("#agents-folder");
      await page.getByRole("heading", { name: "Agents", exact: true }).click();
      const proofOutput = process.env.KOLLAB_PROOF_OUTPUT_DIR || "/tmp/kollab-issue-2597";
      mkdirSync(proofOutput, { recursive: true });
      for (const width of [1280, 820, 390]) {
        await page.setViewportSize({ width, height: 900 });
        for (const theme of ["dark", "light"]) {
          await page.evaluate((mode) => {
            document.documentElement.classList.toggle("dark", mode === "dark");
            document.body.classList.remove("dark");
            document.documentElement.style.colorScheme = mode;
          }, theme);
          const style = await picker.evaluate((node) => {
            const css = getComputedStyle(node);
            return { background: css.backgroundColor, shadow: css.getPropertyValue("--tw-shadow").trim(), border: css.borderTopWidth };
          });
          assert.notEqual(style.background, "rgba(0, 0, 0, 0)", "folder picker retains its fill");
          assert.match(style.shadow, /^(0 0 #0000|0 0 rgb\(0 0 0 \/ 0\)|0 0 rgba\(0, 0, 0, 0\)|none)$/);
          assert.equal(style.border, "0px");
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
          await page.screenshot({ path: path.join(proofOutput, `folder-${width}-${theme}.png`) });
        }
      }
      await picker.focus();
      await page.keyboard.press("Tab");
      await page.keyboard.press("Shift+Tab");
      assert.equal(await picker.evaluate((node) => node.matches(":focus-visible")), true);
      assert.match(await picker.evaluate((node) => getComputedStyle(node).boxShadow), /inset/, "keyboard focus shades the picker");
      await page.screenshot({ path: path.join(proofOutput, "folder-focus-390-light.png") });
      await page.keyboard.press("Enter");
      const pathInput = page.getByRole("textbox", { name: "Folder path" });
      await pathInput.focus();
      await page.keyboard.press("Tab");
      await page.keyboard.press("Shift+Tab");
      assert.equal(await pathInput.evaluate((node) => node.matches(":focus-visible")), true);
      assert.match(await pathInput.evaluate((node) => getComputedStyle(node).boxShadow), /inset/);
      assert.equal(await pathInput.evaluate((node) => getComputedStyle(node).outlineStyle), "none");
      await page.getByRole("button", { name: /Other demo/ }).click();
      assert.match(await picker.innerText(), /other-demo/);
      await picker.click();
      await page.getByRole("button", { name: /Learn demo/ }).click();
      assert.match(await picker.innerText(), /Learn demo/);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    const teamSection = page.locator('section[aria-label="Preview Team"]');
    const aliceRow = teamSection.locator("li").filter({ hasText: "Alice" });
    const aliceButton = aliceRow.getByRole("button", { name: /^Alice/ });
    await aliceButton.waitFor({ state: "visible" });
    assert.equal((await aliceButton.innerText()).match(/Lead/g)?.length, 1, "lead role should appear once on Alice's roster row");
    await page.evaluate(() => {
      document.documentElement.classList.remove("dark");
      document.body.classList.remove("dark");
      document.documentElement.style.colorScheme = "light";
    });
    const proofOutput = process.env.KOLLAB_PROOF_OUTPUT_DIR || "/tmp/kollab-issue-2581";
    mkdirSync(proofOutput, { recursive: true });
    await page.screenshot({ path: path.join(proofOutput, "teams-list-390-light.png"), fullPage: true });
    if (process.env.KOLLAB_TEAMS_LIST_ONLY === "1") {
      console.log("Team roster lead row passed at 390px; saved teams-list-390-light.png.");
      return;
    }
    await teamSection.getByRole("button", { name: "Configure & Launch", exact: true }).click();
    await page.getByRole("heading", { name: "Launch Preview Team", exact: true }).waitFor({ state: "visible" });

    const tree = page.locator('section[aria-labelledby="team-launch-preview-heading"]');
    const bobRow = tree.locator("li").filter({ hasText: longName });
    const name = bobRow.getByText(longName, { exact: false });
    const role = bobRow.getByText(longRole, { exact: true });
    await name.waitFor({ state: "visible" });
    await role.waitFor({ state: "visible" });
    for (const [label, locator] of [["member name", name], ["member role", role]]) {
      assert.equal(await locator.evaluate((node) => node.scrollWidth <= node.clientWidth), true, `full ${label} must be visible without clipping`);
      assert.equal(await locator.evaluate((node) => getComputedStyle(node).textOverflow), "clip", `full ${label} must not be ellipsized`);
    }
    const roleBottom = await role.evaluate((node) => node.getBoundingClientRect().bottom);
    const footerTop = await page
      .getByRole("button", { name: "Launch Team", exact: true })
      .evaluate((button) => button.parentElement.getBoundingClientRect().top);
    assert.ok(
      roleBottom + 12 <= footerTop,
      `complete reporting-tree role must remain 12px clear of the launch footer (${roleBottom} + 12 > ${footerTop})`,
    );
    await page.evaluate(() => {
      document.documentElement.classList.remove("dark");
      document.body.classList.remove("dark");
      document.documentElement.style.colorScheme = "light";
    });
    await page.screenshot({ path: path.join(proofOutput, "team-launch-error-390-light.png"), fullPage: true });
    console.log("Team launch reporting-tree phone preview passed at 390px.");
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
