// Run from the frontend with node tests/sidebar-sync-3335-browser-acceptance.mjs.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const { server, baseUrl } = await openVite();
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH, args: ["--enable-unsafe-swiftshader"] });
try {
  const names = ["Opal", "Jade", "Pearl"];
  const sessions = names.map((name, i) => ({
    session_id: "test-" + name, identity: name.toLowerCase(), name, instance: "test-" + i,
    agent: "coder", active: true, workspace: "/demo/studio", model: "demo-model", profile: "default",
  }));
  const poolEntries = sessions.map(({ identity, name }) => ({
    name: identity, display_name: name, avatar: { kind: "gem" }, agent: "coder", active: true, pool: true,
  }));

  // #3335. Separate storage partitions, one engine. Start with the layout
  // saved by the desktop before the upgrade and an empty phone drawer.
  let shared = { revision: 0, pins: [], rows: null, rooms: [] };
  const paired = async (width) => {
    const client = await openPage(browser, baseUrl, makeFixtures({ sessions, poolEntries }), {
      viewport: { width, height: 900 }, isMobile: width === 390, reducedMotion: "reduce",
    });
    await client.page.route("**/sessions", (route) =>
      route.fulfill({ json: { sessions, offline: [], hidden: [], dock_revision: shared.revision } }));
    await client.page.route("**/sidebar/dock", (route) => {
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON();
        if (body.revision !== shared.revision) return route.fulfill({ status: 409, json: {} });
        shared = { ...body, revision: shared.revision + 1 };
      }
      return route.fulfill({ json: shared });
    });
    return client;
  };
  const desktop = await paired(1440);
  const phone = await paired(390);
  const savedRoom = {
    id: "room-" + "a".repeat(24), name: "Review",
    members: sessions.slice(0, 2).map((s) => ({
      id: s.session_id, name: s.name, gem: s.identity, location: s.workspace, instance: s.instance,
    })),
  };
  await desktop.page.addInitScript(({ pins, room }) => {
    localStorage.setItem("kollab.sidebar.dock", JSON.stringify({ pins, layout: [1, 2], options: { names: false } }));
    localStorage.setItem("kollab.sidebar.rooms", JSON.stringify([room]));
    localStorage.setItem("kollab.sidebar.folded", JSON.stringify({ local: true }));
  }, { pins: sessions.map((s) => JSON.stringify(["pos", s.workspace, s.identity])), room: savedRoom });
  const primary = (p) => p.locator('[data-pin=true][aria-label="Opal"] .dock-star');
  const localGroup = (p) => p.getByRole("button", { name: /This Computer/ }).first();
  await desktop.page.goto(baseUrl);
  await desktop.page.locator(".dock-room").waitFor();
  await primary(desktop.page).waitFor();
  assert.deepEqual(shared.rooms, [savedRoom]);
  assert.deepEqual(shared.rows, [1, 2]);
  assert.equal(await localGroup(desktop.page).getAttribute("aria-expanded"), "false");
  assert.equal(await desktop.page.locator("[data-pin=true] .dock-name").count(), 0);
  const mobile = phone.page;
  await mobile.goto(baseUrl);
  await mobile.locator("[data-sidebar=trigger]:visible").first().click();
  await primary(mobile).waitFor();
  const mobilePins = mobile.locator("[data-pin=true] .dock-name");
  assert.deepEqual(await mobilePins.allTextContents(), names);
  const tops = await mobilePins.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().top));
  assert.ok(tops[0] < tops[1] && tops[1] === tops[2]);
  assert.equal(await localGroup(mobile).getAttribute("aria-expanded"), "true");
  await mobile.getByRole("button", { name: "Actions for Review", exact: true }).click();
  await mobile.getByRole("menuitem", { name: "Rename Room" }).click();
  await mobile.getByLabel("Room Name").fill("Updated from phone");
  await mobile.getByRole("button", { name: "Save", exact: true }).click();
  await desktop.page.locator(".dock-room").filter({ hasText: "Updated from phone" }).waitFor();
  await desktop.page.reload();
  await desktop.page.locator(".dock-room").filter({ hasText: "Updated from phone" }).waitFor();
  assert.equal(shared.revision, 2, "stale browser storage must never replace a shared room");
  assert.deepEqual([...desktop.pageErrors, ...phone.pageErrors], []);
  await phone.context.close();
  await desktop.context.close();
  console.log("Passed desktop migration, shared custom rows, primary pin, phone rename and local display and fold choices.");
} finally {
  await browser.close();
  await server.close();
}
