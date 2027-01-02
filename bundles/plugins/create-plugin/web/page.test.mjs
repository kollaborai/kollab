// The maker's page and a made plugin on the shared store, with an engine the test answers for.
import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { JSDOM } from "jsdom";
import { CreatePluginApp, startDesign } from "./creator.mjs";
import { MadeApp } from "./made.mjs";
import { columnsOf, placePanel } from "./renderer.mjs";
import { PanelStore } from "./store.mjs";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://creator.test/" });
Object.assign(globalThis, { window: dom.window, document: dom.window.document, HTMLElement: dom.window.HTMLElement, Node: dom.window.Node, IS_REACT_ACT_ENVIRONMENT: true });
Object.defineProperty(globalThis, "navigator", { configurable: true, value: dom.window.navigator });
const [{ createRoot }, { act }] = await Promise.all([import("react-dom/client"), import("react")]);
const TEXT = [{ type: "text", text: "Ada opens the shop." }, { type: "checklist", items: [{ text: "Read it", done: false }] }];

function engine(design = null) {
  const files = { One: "# One\nAda opens the shop.\n", Two: "# Two\nSam calls.\n" }, about = {};
  const self = { design, files, about, folder: "book", sent: [], saves: [], agent: { turn: null, state: "idle", message: "", session: null, fill: [], document: null, panels: {}, questions: {} },
    async get(path) { return path === "design" ? { design: self.design, revision: "r", agents: true } : path === "builder" ? { ...self.agent } : path.startsWith("library") ? { folder: self.folder, chatFolder: self.folder === "book" ? null : "book", files: ["book.md"] }
      : { chat: { model: "gpt-x", problem: null }, default: "Everyday", loadouts: [] }; },
    async put(path, body) {
      const name = body.document?.heading ?? "";
      if (path === "library") { self.folder = "book"; return { folder: "book", chatFolder: null, files: ["book.md"] }; }
      if (path === "document/notes") { (about[name] ??= { panels: {}, notes: {} }).notes[body.panel] = body.text; return {}; }
      if (path === "document") {
        if (body.sha !== files[name]) throw Object.assign(new Error("This changed on disk after you opened it."), { status: 409 });
        files[name] = body.text; self.saves.push(body.text);
        return { document: body.document, text: body.text, sha: body.text };
      }
      self.design = body.design; return { revision: "r" };
    },
    async post(path, body) {
      if (path === "document/open") { const name = body.document?.heading ?? ""; return { text: files[name] ?? "", sha: files[name] ?? "", about: structuredClone(about[name] ?? { panels: {}, notes: {} }) }; }
      if (path === "made") return { id: "generated-1", name: body.design.name, path: "/made/here", uses: [] };
      self.sent.push(body);
      self.agent = { turn: body.turn, state: "working", message: "", session: "plugin-1", fill: body.fill, document: body.document, panels: {}, questions: {} };
      return { ...self.agent };
    },
    async delete() { self.agent = { ...self.agent, state: "stopped" }; return { ...self.agent }; } };
  return self;
}
async function open(app, api, first, more = {}) {
  const container = document.body.appendChild(document.createElement("div")), root = createRoot(container);
  const store = new PanelStore({ api, first, pollMs: 2, saveMs: 1, tellMs: 2, ...more });
  await act(async () => root.render(React.createElement(app, { store, api, openAgent() {}, addMade: receipt => { api.added = receipt; }, chatId: "chat-1" })));
  const until = async (ready, what) => { for (let i = 0; i < 400; i += 1) { if (ready()) return; await act(async () => { await new Promise(done => setTimeout(done, 2)); }); } assert.fail(`Never happened: ${what}`); };
  const click = async name => { const found = [...container.querySelectorAll("button")].find(item => (item.getAttribute("aria-label") ?? item.textContent) === name);
    assert.ok(found, `Expected button: ${name}`); await act(async () => found.click()); };
  return { container, store, until, click, close: async () => {
    api.agent = { ...api.agent, state: "stopped" }; // a working agent is looked at for as long as the app is open
    await until(() => !["working", "stopping"].includes(store.getState().agent.state), "the end");
    await act(async () => root.unmount());
  } };
}

test("a template starts one agent on every panel, its work lands in the preview, and later choices reach it", async () => {
  const api = engine(), page = await open(CreatePluginApp, api, startDesign);
  assert.equal(api.sent.length, 0);
  await page.click("Choose template Project Hub");
  await page.until(() => api.sent.length === 1, "the request");
  assert.deepEqual(api.sent[0].fill, ["project-map", "milestone-board", "project-signals"]);
  assert.deepEqual([api.sent[0].chat, api.sent[0].design.templateId], ["chat-1", "project-hub"]);
  assert.match(page.container.textContent, /The agent is filling Project Map, Milestone Board and Signals\./);
  await page.click("Choose bar color Violet");
  assert.equal(api.sent.length, 1, "a busy agent is not interrupted");
  api.agent = { ...api.agent, state: "done", panels: { "milestone-board": { blocks: TEXT, each: false, title: null } } };
  await page.until(() => /Ada opens the shop/.test(page.container.querySelector("[data-panel-id=milestone-board]").textContent), "the panel's content");
  await page.until(() => api.sent.length === 2, "the color");
  assert.deepEqual([api.sent[1].fill, api.sent[1].design.themeId], [[], "orchid"]);
  await page.until(() => api.design?.pages[0].panels[1].blocks.length === 2, "the saved design");
  await page.close();
});

test("what the person says goes behind what is already in the field", async () => {
  const fields = {}; let talking; const Dictate = ({ field, onText, onBusy }) => { fields[field] = onText; talking = onBusy; return null; };
  const api = engine(), page = await open(CreatePluginApp, api, startDesign, { Dictate }), title = startDesign().pages[0].panels[0].title;
  await page.click(`Change ${title}`);
  const say = fields["What should this panel do?"], purpose = () => page.store.getState().design.pages[0].panels[0].instruction, before = purpose();
  const fill = () => page.container.querySelector(`[aria-label="Fill ${title}"]`).disabled;
  await act(async () => talking(true));
  assert.equal(fill(), true, "it is not sent without the words");
  await act(async () => { say("Keep it short."); talking(false); });
  assert.equal(fill(), false);
  assert.equal(purpose(), `${before} Keep it short.`);
  await act(async () => fields["What should this panel do?"]("x".repeat(1000)));
  assert.equal(purpose().length, 1000);
  assert.match(page.container.textContent, /the end is missing/);
  await page.close();
});

test("a question is answered on its panel and Stop stops", async () => {
  const api = engine(), page = await open(CreatePluginApp, api, startDesign);
  await page.click("Refresh Story Atlas");
  await page.until(() => api.sent.length === 1, "the request");
  api.agent = { ...api.agent, state: "done", questions: { "story-atlas": { text: "Which book?", choices: ["One", "Two"], document: null } } };
  await page.until(() => page.container.querySelector(".question"), "the question");
  await page.click("Two");
  await page.until(() => api.sent.length === 2, "the answer");
  assert.deepEqual([api.sent[1].answer, api.sent[1].fill], [{ panel: "story-atlas", text: "Two" }, ["story-atlas"]]);
  await page.click("Stop the agent");
  await page.until(() => /The agent was stopped/.test(page.container.textContent), "stopped");
  await page.close();
});

test("a made plugin ticks, hides, brings back and updates its panels, and remembers", async () => {
  const design = startDesign("research-desk"); design.name = "My Desk"; design.pages[0].panels[0].blocks = [{ type: "heading", text: "source shelf" }, ...TEXT];
  const api = engine(design), page = await open(MadeApp, api);
  await act(async () => page.container.querySelector("input[type=checkbox]").click());
  await page.until(() => api.design.pages[0].panels[0].blocks[2].items[0].done, "the saved tick");
  assert.equal(page.container.querySelector("[data-panel-id=source-shelf] h5"), null, "the title is not there twice");
  await page.click("Hide Source Shelf");
  assert.equal(page.container.querySelector("[data-panel-id=source-shelf]"), null);
  await page.click("Show Source Shelf");
  assert.match(page.container.querySelector("[data-panel-id=source-shelf]").textContent, /Ada opens the shop/);
  await page.click("Refresh Source Shelf");
  await page.until(() => api.sent.length === 1, "the update");
  assert.deepEqual(api.sent[0].fill, ["source-shelf"]);
  await page.close();
});

test("a made plugin's layout is edited in place, with the maker's own editor", async () => {
  const design = startDesign("research-desk"); design.name = "My Desk";
  const api = engine(design), page = await open(MadeApp, api), { grid, panels: { length: before } } = design.pages[0];
  assert.equal(page.container.querySelector(".panel-icon"), null, "a plugin in use shows no building tools");
  await page.click("Edit Layout");
  await page.click("Panel");
  await page.click("1 Column");
  await page.until(() => api.design.pages[0].panels.length === before + 1 && api.design.pages[0].grid === "focus", "the saved layout");
  assert.doesNotMatch(page.container.textContent, /Start From a Template|Make Plugin/, "templates and making are Create Plugin's");
  await page.click("Undo layout change");
  await page.click("Done Editing");
  assert.doesNotMatch(page.container.textContent, /Drag Panel/);
  assert.equal(page.container.querySelector(".panel-icon"), null);
  await page.until(() => api.design.pages[0].grid === grid, "the undone columns");
  assert.equal(api.design.name, "My Desk");
  await page.close();
});

const titles = page => Object.fromEntries(columnsOf(page).map(({ zone, panels }) => [zone, panels.map(panel => panel.id)]));
const shown = container => Object.fromEntries([...container.querySelectorAll("[data-zone]")].map(zone => [zone.dataset.zone, [...zone.querySelectorAll("[data-panel-id]")].map(panel => panel.dataset.panelId)]));

test("a panel lands where it is dropped in every layout, and the layouts keep it", () => {
  const panel = (id, zone) => ({ id, zone, hidden: false }), page = { grid: "triad", panels: [panel("a", "left"), panel("b", "main"), panel("c", "right"), panel("d", "right")] };
  placePanel(page, page.panels[0], "right", "d");
  assert.deepEqual(titles(page), { left: [], main: ["b"], right: ["c", "a", "d"] });
  page.grid = "split";
  assert.deepEqual(titles(page), { left: [], main: ["b", "c", "a", "d"] });
  placePanel(page, page.panels.find(item => item.id === "b"), "main", "a");
  assert.deepEqual(titles(page), { left: [], main: ["c", "b", "a", "d"] });
  placePanel(page, page.panels.find(item => item.id === "c"), "main");
  assert.deepEqual(titles(page), { left: [], main: ["b", "a", "d", "c"] });
  placePanel(page, page.panels.find(item => item.id === "d"), "left");
  page.grid = "focus";
  assert.deepEqual(titles(page), { main: ["d", "b", "a", "c"] });
});

test("components and panels are dropped into the page itself, on a new page too", async () => {
  const api = engine(), page = await open(CreatePluginApp, api, startDesign), { container } = page;
  const drag = async (from, to) => {
    const data = {}, dataTransfer = { setData: (type, value) => { data[type] = value; }, getData: type => data[type] ?? "" };
    for (const [target, type] of [[from, "dragstart"], [to, "dragover"], [to, "drop"]]) await act(async () => {
      target.dispatchEvent(Object.assign(new dom.window.Event(type, { bubbles: true, cancelable: true }), { dataTransfer, clientY: -1 }));
    });
  };
  const icon = () => container.querySelector(".panel-icon"), grip = id => container.querySelector(`[data-panel-id=${id}] > header`);
  const panel = id => container.querySelector(`[data-panel-id=${id}]`), zone = id => container.querySelector(`[data-zone=${id}]`);
  await drag(icon(), panel("scene-desk"));
  assert.deepEqual(shown(container), { left: ["story-atlas"], main: ["panel-1", "scene-desk"], right: ["continuity-watch"] });
  assert.ok(container.querySelector("#purpose-panel-1"), "a new panel asks what it should do");
  const point = async (target, type) => act(async () => { target.dispatchEvent(Object.assign(new dom.window.Event(type, { bubbles: true, cancelable: true }), { clientY: -1 })); });
  await point(panel("story-atlas"), "dragenter");
  assert.match(panel("story-atlas").className, /is-next/);
  await point(zone("left"), "dragenter");
  await point(panel("story-atlas"), "dragleave"); // the browser tells what was left after what was entered
  assert.match(zone("left").className, /is-last/, "the mark stays over the empty part of a column");
  await point(container.querySelector(".template-card"), "dragover");
  assert.doesNotMatch(zone("left").className, /is-/, "and goes away outside of the page");
  await drag(grip("continuity-watch"), zone("left"));
  assert.deepEqual(shown(container), { left: ["story-atlas", "continuity-watch"], main: ["panel-1", "scene-desk"], right: [] });
  await page.click("Undo layout change");
  assert.deepEqual(shown(container).right, ["continuity-watch"]);
  await page.click("Add Page");
  assert.deepEqual(shown(container), { left: [], main: [], right: [] });
  await drag(icon(), zone("right"));
  assert.deepEqual(shown(container), { left: [], main: [], right: ["panel-2"] });
  await page.click("Move New Panel to the center");
  assert.deepEqual(shown(container).main, ["panel-2"]);
  assert.equal(api.sent.length, 0, "arranging alone starts no agent");
  await page.close();
});

test("the chapters are listed, edited and saved, and the side panels are about the one that is open", async () => {
  const api = engine(), page = await open(CreatePluginApp, api, startDesign), { container, click, until } = page;
  const type = async (field, value) => act(async () => {
    Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value").set.call(field, value);
    field.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
  });
  const pick = title => act(async () => [...container.querySelectorAll(".mc-documents li button")].find(item => item.textContent.startsWith(title)).click());
  const text = () => container.querySelector(".mc-editor textarea"), panel = id => container.querySelector(`[data-panel-id=${id}]`);
  await click("Add Page");
  for (const [n, purpose] of [[1, "List my chapters"], [2, "Edit the chapter here"], [3, "Outline this chapter"], [4, "Do not touch"]]) {
    await click("Panel");
    await type(container.querySelector(`#purpose-panel-${n}`), purpose);
  }
  await click("Done with New Panel");
  await act(async () => page.store.ask(["panel-1", "panel-2", "panel-3", "panel-4"]));
  const item = title => ({ title, file: "book.md", heading: title, nth: 0 }), plain = title => ({ file: "book.md", heading: title, nth: 0 });
  api.agent = { ...api.agent, state: "done", panels: {
    "panel-1": { blocks: [{ type: "documents", items: [item("One"), item("Two")] }], each: false, title: "Chapters" }, "panel-2": { blocks: [{ type: "editor" }], each: false, title: "Chapter" },
    "panel-3": { blocks: [], each: true, title: "Outline" }, "panel-4": { blocks: [{ type: "notes" }], each: false, title: "Do Not Touch" } } };
  await until(() => panel("panel-1").textContent.includes("Two"), "the chapter list");
  assert.deepEqual(["panel-1", "panel-3", "panel-4"].map(id => panel(id).getAttribute("aria-label")), ["Chapters", "Outline", "Do Not Touch"]);
  assert.ok([...container.querySelectorAll("button")].find(item => item.getAttribute("aria-label") === "Refresh Outline").disabled, "nothing to write about yet");

  await pick("One");
  await until(() => text()?.value.includes("Ada opens"), "the chapter in the editor");
  await type(text(), "# One\nAda sells the shop.\n");
  await click("Undo");
  assert.match(text().value, /Ada opens/);
  await click("Redo");
  assert.match(text().value, /Ada sells/);
  await pick("Two");
  await until(() => text()?.value.includes("Sam calls"), "the second chapter");
  assert.match(panel("panel-1").textContent, /OneNot saved/, "leaving a chapter does not lose what was typed");
  await pick("One");
  await until(() => text()?.value.includes("Ada sells"), "the unsaved text again");
  await click("Save");
  await until(() => api.saves.length === 1, "the save");
  assert.deepEqual(api.saves, ["# One\nAda sells the shop.\n"]);

  await type(panel("panel-4").querySelector("textarea"), "Ada keeps the ring off.");
  await until(() => api.about.One?.notes["panel-4"], "the saved note");
  await click("Refresh Outline");
  await until(() => api.sent.length === 2, "the task");
  assert.deepEqual([api.sent[1].fill, api.sent[1].document], [["panel-3"], plain("One")]);
  assert.ok(panel("panel-3").querySelector(".mc-working"), "a sign that the agent works on it");
  await pick("Two");
  await until(() => text()?.value.includes("Sam calls"), "the second chapter again");
  assert.equal(panel("panel-3").querySelector(".mc-working"), null, "but not on the other chapter");
  assert.equal(panel("panel-4").querySelector("textarea").value, "", "notes belong to their chapter");
  api.about.One.panels["panel-3"] = { blocks: TEXT, of: api.files.One, at: 1 };
  api.agent = { ...api.agent, state: "done", panels: { "panel-3": { blocks: TEXT, each: true, title: null } } };
  await until(() => page.store.getState().agent.state === "done", "the result");
  assert.doesNotMatch(panel("panel-3").textContent, /Ada opens the shop/);
  await pick("One");
  await until(() => /Ada opens the shop/.test(panel("panel-3").textContent), "the outline of the first chapter");

  await type(text(), "# One\nMine.\n");
  api.files.One = "# One\nFrom elsewhere.\n";
  await click("Save");
  await until(() => /changed on disk/.test(container.textContent), "the warning");
  assert.equal(api.saves.length, 1);
  await click("Save Mine");
  await until(() => api.saves.length === 2, "the save over it");
  await page.close();
});

test("a note is on the page and with the agent from the first letter, not only once it is saved", async () => {
  const item = heading => ({ title: heading, file: "book.md", heading, nth: 0 }), design = startDesign();
  design.pages = [{ id: "overview", label: "Overview", grid: "triad", panels: [
    { id: "list", title: "Chapters", zone: "left", summary: "", instruction: "List.", hidden: false, each: false, blocks: [{ type: "documents", items: [item("One"), item("Two")] }] },
    { id: "text", title: "Editor", zone: "main", summary: "", instruction: "Edit.", hidden: false, each: false, blocks: [{ type: "editor" }] },
    { id: "outline", title: "Outline", zone: "right", summary: "", instruction: "Outline.", hidden: false, each: true, blocks: [] },
    { id: "keep", title: "Do Not Touch", zone: "right", summary: "", instruction: "Notes.", hidden: false, each: false, blocks: [{ type: "notes" }] }] }];
  const api = engine(design), page = await open(MadeApp, api, null, { saveMs: 400 }), note = () => page.container.querySelector(".mc-notes");
  const post = api.post; let known = null;
  api.post = async (path, body) => { if (path === "builder") known = api.about.One?.notes.keep; return post(path, body); };
  const write = text => act(async () => { Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(note(), text); note().dispatchEvent(new window.Event("input", { bubbles: true })); });
  await page.click("One"); await page.until(() => note() && /Ada opens/.test(page.container.querySelector(".mc-editor textarea").value), "the first chapter");
  await write("The red coat is on purpose.");
  await page.click("Two"); await page.until(() => note()?.value === "" && /Sam/.test(page.container.querySelector(".mc-editor textarea").value), "the second chapter");
  await page.click("One"); await page.until(() => /Ada opens/.test(page.container.querySelector(".mc-editor textarea")?.value), "the first chapter again");
  assert.equal(note().value, "The red coat is on purpose.");
  await write("The red coat stays.");
  await page.click("Refresh Outline"); await page.until(() => api.sent.length === 1, "the task");
  assert.equal(known, "The red coat stays.", "what the agent may not touch is saved before it starts");
  await page.close();
});

test("a made plugin is one click away from Kollab's own review of it", async () => {
  const api = engine(), page = await open(CreatePluginApp, api, startDesign);
  await page.click("Make Plugin");
  await page.until(() => /is made/.test(page.container.textContent), "the made plugin");
  assert.doesNotMatch(page.container.textContent, /\/made\/here/, "a folder path helps nobody");
  await page.click("Add to Kollab");
  assert.equal(api.added.id, "generated-1");
  await page.close();
});

test("the files come from the open chat's folder until a list of documents is made", async () => {
  const fresh = Object.assign(engine(), { folder: "elsewhere" }), one = await open(CreatePluginApp, fresh, startDesign);
  await one.until(() => one.store.getState().library, "the folder");
  assert.equal(one.store.getState().library.folder, "book");
  await one.close();

  const design = startDesign();
  design.pages[0].panels[0].blocks = [{ type: "documents", items: [{ title: "One", file: "book.md", heading: "One", nth: 0 }] }];
  const listed = Object.assign(engine(design), { folder: "elsewhere" }), two = await open(CreatePluginApp, listed, startDesign), title = design.pages[0].panels[0].title;
  await two.until(() => two.store.getState().library, "the folder");
  assert.equal(two.store.getState().library.folder, "elsewhere", "a list keeps its own folder");
  await two.click(`Change ${title}`);
  assert.match(two.container.textContent, /Files from elsewhere/);
  await two.click("Use the files from book");
  await two.until(() => /Files from book/.test(two.container.textContent), "the other folder");
  await two.close();
});
