// The home of the real web UI says Ready only while the provider of the chosen folder can answer (#3353).
// Run with: node tests/home-provider-3353.browser.mjs
import assert from "node:assert/strict";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, pickModel } from "./learn-browser-acceptance.mjs";

const provider = (name, ready, model = "gpt-test") => ({ name, provider: "openai", model, api_key_set: ready, ready });
const startsOn = (profile) => ({ name: "mine", profile, provider: "openai", model: "gpt-test", effort: "" });
// What the engine lists for each folder. A folder's own config can give a shared provider a key, or add its own.
const folders = {
  "": { profiles: [provider("default", false)] },
  "/work/with-key": { profiles: [provider("default", true)] },
  "/work/own-provider": {
    profiles: [provider("default", true), provider("local", false)],
    default_loadout: startsOn("local"),
  },
  "/work/no-model": { profiles: [provider("default", true, "")] },
  "/work/model-from-profile": { profiles: [provider("default", true, "")], default_loadout: startsOn("default") },
  "/work/back": { profiles: [provider("default", true)] },
  "/work/slow": { profiles: [provider("default", false)] },
  "/work/slow-too": { profiles: [provider("default", false)] },
  "/work/unreadable": null,
  "/work/slow-unreadable": null,
};
let failedAtStart = 0; // how often the engine failed to list the providers of its own folder
// The engine's answer for these folders comes when the test sends it.
const held = () => {
  let send;
  const sent = new Promise((resolve) => { send = resolve; });
  return { sent, send };
};
const later = Object.fromEntries(["/work/slow", "/work/slow-too", "/work/slow-unreadable"].map((path) => [path, held()]));
let refuseStart = false;
let start = null; // holds the answer to a start back
let chatGone = false; // the open chat was closed elsewhere: the engine lists it no longer
// Opening a team's sheet reads the providers again.
const persona = {
  name: "alice", roster: "test", display_name: "Alice", avatar: { kind: "gem" }, color: [36, 117, 190], agent: "coder", role: "Lead",
  personality: "", skills: [], profile: "default", prompt: "", caste: "lead", role_aliases: [],
};
const team = {
  name: "crew", description: "", roster: "test", lead: "alice", source: "project", path: "/crew.json",
  members: [{ persona, role: "Lead", agent: "coder", profile: "default", prompt: "", reports_to: null }],
};

const fixtures = makeFixtures({ recentFolders: Object.keys(folders).filter(Boolean) });
const fixture = {
  ...fixtures,
  async respond(route) {
    const url = new URL(route.request().url());
    const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
    if (endpoint === "/profiles") {
      const path = url.searchParams.get("workspace") ?? "";
      const folder = folders[path];
      await later[path]?.sent;
      if (!path && failedAtStart < 2) {
        failedAtStart += 1;
        return route.fulfill({ status: 500, json: { detail: "The providers cannot be read." } });
      }
      if (!folder) return route.fulfill({ status: 400, json: { detail: "This folder cannot be read." } });
      return route.fulfill({ json: { active: "default", providers: [], default_loadout: null, ...folder } });
    }
    if (endpoint === "/sessions" && route.request().method() === "GET" && chatGone) {
      return route.fulfill({ json: { sessions: [], hidden: [] } });
    }
    if (endpoint === "/sessions" && route.request().method() === "POST" && refuseStart) {
      await start?.sent;
      return route.fulfill({ status: 500, json: { detail: "The session could not start." } });
    }
    if (endpoint === "/teams") return route.fulfill({ json: { teams: [team], problems: [] } });
    if (endpoint === "/profiles/choices") {
      const choices = [{ profile: "default", provider: "openai", model: "gpt-test", effort: "" }];
      return route.fulfill({ json: { choices, discovery: {} } });
    }
    return fixtures.respond(route);
  },
};

const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const { page, pageErrors } = await openPage(browser, baseUrl, fixture);
  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  const home = page.locator("#app-main-pane");

  const offersProvider = async (when) => {
    await home.getByText("Kollab needs an AI provider before it can reply. Add one to start.").waitFor();
    assert.equal(await home.getByText(/Ready on/).count(), 0, when);
    assert.equal(await home.getByRole("button", { name: "Start Session", includeHidden: true }).count(), 0, when);
  };
  const isReady = async () => {
    await home.getByText(/^Ready on /).waitFor();
    await home.getByRole("button", { name: "Start Session", includeHidden: true }).waitFor();
  };
  const options = async (change) => {
    await page.getByTestId("new-session-options").click();
    await change();
    await page.keyboard.press("Escape");
    await page.locator("#new-session-workspace").waitFor({ state: "hidden" });
  };
  const pickFolder = async (folder) => {
    await page.locator("#new-session-workspace").click();
    await page.getByTitle(folder, { exact: true }).first().click();
    await page.getByLabel("Folder path").waitFor({ state: "hidden" });
  };
  const chooseFolder = (folder) => options(() => pickFolder(folder));

  // The page asks again when its first request fails, says why when that fails too, and claims nothing until then.
  await home.getByText("The providers cannot be read.").waitFor();
  assert.equal(await home.getByText(/^Ready on /).count(), 0);
  assert.equal(failedAtStart, 2);
  await page.reload({ waitUntil: "domcontentloaded" });
  await offersProvider("no key in the engine's own folder");
  // A chat opened while the page still connects throws the page's first answer away: home asks again when it is back.
  later[""] = held();
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByText("Remote Coder").first().click();
  await page.getByRole("textbox").last().waitFor();
  later[""].send();
  chatGone = true;
  await offersProvider("back from that chat");

  await chooseFolder("/work/with-key");
  await isReady(); // the same provider name, with a key here
  await chooseFolder("/work/own-provider");
  await offersProvider("the folder's default runs on a provider that only this folder has");

  await chooseFolder("/work/model-from-profile");
  await isReady();
  await chooseFolder("/work/no-model");
  await offersProvider("a key, and no model to ask");

  // Two reads of one folder, and the answer to the first comes last: what the second one said stays.
  await chooseFolder("/work/with-key");
  await isReady();
  const readAgain = async () => {
    await page.getByTestId("new-session-options").click();
    await page.getByRole("button", { name: "Launch a Team", exact: true }).click();
    const asked = page.waitForRequest((request) => request.url().includes("/profiles?"));
    await page.getByRole("button", { name: "Configure & Launch", exact: true }).click();
    const request = await asked;
    const dialogs = page.getByRole("dialog"); // the sheet, then the list of teams
    for (let open = await dialogs.count(); open; open = await dialogs.count()) {
      await page.keyboard.press("Escape");
      await dialogs.nth(open - 1).waitFor({ state: "detached", timeout: 60_000 });
    }
    return request;
  };
  const first = later["/work/with-key"] = held();
  const withKey = folders["/work/with-key"];
  folders["/work/with-key"] = { profiles: [provider("default", false)] };
  const asked = await readAgain();
  delete later["/work/with-key"];
  folders["/work/with-key"] = withKey;
  await (await (await readAgain()).response()).finished();
  first.send();
  await (await asked.response()).finished();
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  await isReady();
  assert.equal(await home.getByText(/needs an AI provider/).count(), 0, "a late answer");
  // A later read that fails: what home knew may be out of date.
  folders["/work/with-key"] = null;
  await readAgain();
  await home.getByText("This folder cannot be read.").waitFor();
  assert.equal(await home.getByText(/^Ready on /).count(), 0, "a failed read");
  folders["/work/with-key"] = withKey;
  await readAgain();
  await isReady();
  // Back in a folder that cannot be read by now: an answer to the first visit does not count, not even before the new one.
  const visit = later["/work/back"] = held();
  const askedThen = page.waitForRequest((request) => request.url().includes("/profiles?") && request.url().includes("back"));
  await chooseFolder("/work/back");
  const firstVisit = await askedThen;
  await chooseFolder("/work/with-key");
  await isReady();
  const visitAgain = later["/work/back"] = held();
  folders["/work/back"] = null;
  await chooseFolder("/work/back");
  visit.send();
  await (await firstVisit.response()).finished();
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  assert.equal(await home.getByText(/^Ready on /).count(), 0, "an answer to the first visit");
  visitAgain.send();
  await home.getByText("This folder cannot be read.").waitFor();
  // Left while a refresh was open, and back before the other folder answered: what was shown before is out.
  await chooseFolder("/work/with-key");
  await isReady();
  const refresh = later["/work/with-key"] = held();
  const between = later["/work/back"] = held();
  await readAgain();
  await chooseFolder("/work/back");
  delete later["/work/with-key"];
  folders["/work/with-key"] = { profiles: [provider("default", false)] };
  await chooseFolder("/work/with-key");
  await offersProvider("back from a folder that had not answered");
  refresh.send();
  between.send();
  folders["/work/with-key"] = withKey;
  await readAgain();
  await isReady();

  // Home says nothing about a folder it has no answer for: not while the engine works on it, not when it fails.
  await chooseFolder("/work/with-key");
  await isReady();
  await chooseFolder("/work/slow");
  await home.getByText(/^Ready on /).waitFor({ state: "detached" });
  assert.equal(await home.getByText(/needs an AI provider/).count(), 0);
  later["/work/slow"].send();
  await offersProvider("the slow folder's answer");
  await chooseFolder("/work/with-key");
  await isReady();
  await chooseFolder("/work/unreadable");
  await home.getByText("This folder cannot be read.").waitFor();
  assert.equal(await home.getByText(/^Ready on /).count(), 0);

  // A model picked by hand stays picked, and its provider is still the one of the chosen folder.
  await chooseFolder("/work/with-key");
  await isReady();
  await options(async () => {
    await page.locator("#new-session-model").click();
    await pickModel(page, "default", /gpt-test/);
    await page.getByRole("option", { name: /gpt-test/ }).first().waitFor({ state: "hidden" });
  });
  await isReady();
  await chooseFolder("/learn-demo");
  await offersProvider("picked by hand, then a folder without the key");
  await chooseFolder("/work/with-key");
  await isReady();

  // An answer that comes later stands beside the reason a session did not start, and does not take that away.
  refuseStart = true;
  const startFailsThenAnswer = async (folder, arrived) => {
    await chooseFolder(folder);
    await home.getByRole("button", { name: "Start Session" }).click();
    await home.getByText("The session could not start.").waitFor();
    later[folder].send();
    await arrived.waitFor();
    assert.equal(await home.getByText("The session could not start.").count(), 1, folder);
  };
  await startFailsThenAnswer("/work/slow-unreadable", home.getByText("This folder cannot be read."));
  await startFailsThenAnswer("/work/slow-too", home.getByRole("button", { name: "Add Provider" }));

  // The form stays open while a session starts. A folder left in it and picked again is asked about again.
  await chooseFolder("/work/with-key");
  await home.getByRole("button", { name: "Start Session", includeHidden: true }).waitFor();
  await options(async () => {
    start = held();
    const starts = page.waitForRequest((request) => request.method() === "POST" && request.url().endsWith("/sessions"));
    await page.getByRole("dialog").getByRole("button", { name: "Start Session" }).click();
    await starts;
    folders["/work/with-key"] = { profiles: [provider("default", false)] };
    await pickFolder("/work/no-model");
    await pickFolder("/work/with-key");
    start.send();
    await page.getByRole("dialog").getByText("The session could not start.").waitFor();
  });
  await home.getByRole("button", { name: "Add Provider" }).click();
  await page.getByRole("dialog").getByText("Add Provider").first().waitFor();
  assert.deepEqual(pageErrors, []);
  console.log("PASS home offers Add Provider while the chosen folder's provider cannot answer");
} finally {
  await browser?.close();
  await server.close();
}
