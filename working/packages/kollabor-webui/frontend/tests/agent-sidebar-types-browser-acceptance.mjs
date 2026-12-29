import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const screenshotDir = process.env.AGENT_SIDEBAR_SCREENSHOT_DIR
  ? path.resolve(process.env.AGENT_SIDEBAR_SCREENSHOT_DIR)
  : process.env.KOLLAB_BROWSER_ARTIFACT_DIR
    ? path.resolve(process.env.KOLLAB_BROWSER_ARTIFACT_DIR)
    : path.join(repoRoot, "docs/screenshots");
const agentTypes = [
  "coder",
  "community",
  "creative-writer",
  "data-analyst",
  "default",
  "kollabor",
  "koordinator",
  "maintainer",
  "native",
  "pr-shepherd",
  "release-planner",
  "research",
  "system",
  "tech-dude",
  "technical-writer",
  "triager",
];

function displayName(type) {
  return type.split("-").map((part) => part[0].toUpperCase() + part.slice(1)).join(" ");
}

function sidebarFixtures() {
  const poolEntries = agentTypes.map((type) => ({
    name: type,
    identity: type,
    roster: "sidebar-demo",
    display_name: `${displayName(type)} Agent`,
    avatar: { kind: "gem" },
    color: [68, 116, 153],
    agent: type === "default" ? "" : type,
    agent_type: type,
    profile: "default",
    available: true,
    active: true,
    pool: true,
  }));
  poolEntries.push({
    name: "remote-coder",
    identity: "remote-coder",
    roster: "sidebar-demo",
    display_name: "Remote Coordinator",
    avatar: { kind: "gem" },
    color: [105, 88, 157],
    agent: "koordinator",
    agent_type: "coordinator",
    profile: "default",
    available: true,
    active: true,
    pool: true,
  });

  const sessions = agentTypes.slice(0, 12).map((type, index) => ({
    session_id: `sidebar-session-${type}`,
    name: `${displayName(type)} Session`,
    identity: type,
    agent: type,
    profile: "default",
    workspace: index < 8 ? "/sidebar-demo/alpha" : "/sidebar-demo/beta",
    active: true,
  }));
  const offline = agentTypes.slice(12).map((type) => ({
    identity: type,
    workspace: "/sidebar-demo/beta",
    last_ran: 1_760_000_000,
  }));
  const remoteOnlyAgent = {
    name: "remote-only-agent",
    device: "remote-build",
    network: "learn-test",
    workspace: "/remote/demo",
    handle: "remote-session-2",
    state: "idle",
    last_seen: 2,
  };
  // A device that reports the bundle its agent runs (#662).
  // Keep the remote agent and role IDs stable while the row shows its role title.
  const remoteClaimsAgent = {
    name: "claims-agent",
    device: "remote-build",
    network: "learn-test",
    workspace: "/remote/demo",
    handle: "remote-session-3",
    state: "idle",
    last_seen: 3,
    agent_type: "claims-agent",
    display_name: "Claims Specialist",
    division: "Claims",
  };
  const offlineWithoutType = {
    identity: "offline-without-type",
    display_name: "Offline Without Type",
    avatar: { kind: "gem" },
    color: [120, 120, 120],
    workspace: "/sidebar-demo/beta",
    last_ran: 1_760_000_001,
  };
  return makeFixtures({
    poolEntries,
    sessions,
    offline,
    additionalOfflineAgents: [offlineWithoutType],
    additionalRemoteAgents: [remoteOnlyAgent, remoteClaimsAgent],
  });
}

async function main() {
  const { server, baseUrl } = await openVite();
  let browser;
  try {
    const chromePath = process.env.CHROME_PATH
      ?? (process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : undefined);
    browser = await chromium.launch({
      headless: true,
      ...(chromePath ? { executablePath: chromePath } : {}),
      args: process.platform === "linux" ? ["--no-sandbox"] : [],
    });

    const captures = [
      { width: 390, height: 844, isMobile: true },
      { width: 820, height: 1180, isMobile: false },
      { width: 1440, height: 900, isMobile: false },
    ];
    const themes = ["dark", "light"];
    let expectedOrder;

    for (const theme of themes) for (const capture of captures) {
      const view = await openPage(
        browser,
        baseUrl,
        sidebarFixtures(),
        { viewport: { width: capture.width, height: capture.height }, isMobile: capture.isMobile },
      );
      try {
        await view.page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
        if (theme === "light") {
          await view.page.evaluate(() => document.documentElement.classList.remove("dark"));
        }
        const trigger = view.page.locator('[data-sidebar="trigger"]');
        if (capture.width < 1024) {
          await trigger.waitFor({ state: "visible" });
          await trigger.click();
        }
        const rows = view.page.locator("[data-dock-key]");
        const claims = rows.filter({ hasText: "Claims Specialist" });
        await claims.waitFor();
        await rows.filter({ hasText: "Offline Without Type" }).waitFor();
        const expectedTypes = agentTypes.map(displayName);
        const details = await rows.evaluateAll((buttons) => buttons.map((row) => {
          const label = row.parentElement.querySelector(":scope > span[hidden][id]");
          return {
            name: row.querySelector(".dock-name")?.textContent,
            role: label?.textContent ?? null,
            referenced: label && row.getAttribute("aria-describedby")?.split(" ")[0] === label.id,
            remote: row.title.includes(" on remote-build"),
          };
        }));
        const labels = details.map((row) => row.role);
        assert.ok(details.every((row) => !row.role || row.referenced));
        for (const type of expectedTypes) {
          assert.ok(labels.includes(type), type + " missing at " + capture.width + "px");
        }
        assert.equal(labels.filter(Boolean).length, expectedTypes.length + 1);
        assert.equal(await view.page.locator("[data-agent-type-glyph]").count(), 0);
        const remote = Object.fromEntries(details.filter((row) => row.remote).map((row) => [row.name, row.role]));
        assert.deepEqual(remote, {
          "Remote Coordinator": null,
          "Remote Only Agent": null,
          "Claims Specialist": "Claims Specialist",
        }, "use only the remote device's role, even when a local name matches");

        const untyped = rows.filter({ hasText: "Offline Without Type" });
        assert.equal(details.find((row) => row.name === "Offline Without Type")?.role, null);
        const baseline = (await untyped.boundingBox()).height;
        assert.ok(baseline > 0);
        const sizes = await rows.evaluateAll((buttons) => buttons.map((row) => ({
          height: row.getBoundingClientRect().height,
          nameHeight: row.querySelector(".dock-name")?.getBoundingClientRect().height,
        })));
        for (const { height, nameHeight } of sizes) {
          assert.equal(height, baseline, "metadata must not change row height");
          assert.ok(nameHeight > 0 && nameHeight <= 22, "row name must stay on one line");
        }

        const sidebarText = await view.page.locator('[data-sidebar="sidebar"]').innerText();
        assert.match(sidebarText, /alpha/i, "first workspace-folder group is missing");
        assert.match(sidebarText, /beta/i, "second workspace-folder group is missing");
        const order = labels.join(",");
        if (expectedOrder === undefined) expectedOrder = order;
        else assert.equal(order, expectedOrder, `agent order changed at ${capture.width}px`);

        const dimensions = await view.page.evaluate(() => ({
          width: innerWidth,
          documentWidth: document.documentElement.scrollWidth,
        }));
        assert.ok(dimensions.documentWidth <= dimensions.width + 1, `horizontal overflow at ${capture.width}px`);
        await view.page.evaluate(async () => {
          await document.fonts.ready;
          await Promise.allSettled(document.getAnimations()
            .filter((animation) => animation.effect?.getTiming().iterations === 1)
            .map((animation) => animation.finished));
        });
        await claims.scrollIntoViewIfNeeded();
        // Scrolling dismisses a tooltip. Let the drawer finish scrolling before focus.
        await view.page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        if (!capture.isMobile) {
          await claims.focus();
          const card = view.page.locator('.dock-tag[data-state$="open"] .dock-type').first();
          await card.waitFor({ timeout: 6000 });
          assert.equal(await card.innerText({ timeout: 3000 }), "Claims Specialist");
        }
        await view.page.evaluate(async () => {
          await document.fonts.ready;
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        });
        fs.mkdirSync(screenshotDir, { recursive: true });
        const screenshot = `agent-sidebar-types-${theme}-${capture.width}.png`;
        await view.page.screenshot({ path: path.join(screenshotDir, screenshot), animations: "disabled" });
        assert.deepEqual(view.pageErrors, [], view.pageErrors.join(" | "));
        assert.deepEqual(view.consoleErrors, [], view.consoleErrors.join(" | "));
        assert.equal(view.externalRequests.length, 0, "browser attempted an external API request");
        console.log(`Captured ${theme} ${capture.width}x${capture.height}: ${screenshot} (${labels.length} agents)`);
      } finally {
        await view.context.close();
      }
    }
    console.log("Sidebar type browser acceptance passed with mocked API data.");
  } finally {
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
