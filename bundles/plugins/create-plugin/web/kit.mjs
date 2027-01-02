import React from "react";
import { Talk, useStore } from "./live.mjs";
import { columnsOf, PageView, placePanel } from "./renderer.mjs";
import { findPanel, kindOf, NEW_PANEL } from "./store.mjs";

// What the maker's page and a made plugin share: the live page, its panels' settings, and the agent.
const h = React.createElement;
const MAX_PURPOSE = 1000; // the same as in python/panel_engine.py: a minute of talking fits
export { useStore };
export const PANEL_STATES = { waiting: "Waiting for the Agent", working: "The Agent Is Working", failed: "Failed" };

// One model for the plugin's agent: the open chat's, unless the person picks another. `models` is null until the list came.
export function ModelPicker({ store }) {
  const { models, chat: chatId, loadout } = useStore(store);
  const chat = models?.chat;
  const fallback = models?.loadouts.find(item => item.name === models.default)?.model;
  const usesChat = models ? chat && !chat.problem : chatId;
  const known = usesChat ? chat?.model : fallback;
  return h("div", { className: "model-picker" },
    h("label", { htmlFor: "builder-model" }, "Model"),
    h("select", { id: "builder-model", value: loadout ?? "", onChange: event => store.set({ loadout: event.target.value || null }),
      "aria-describedby": chat?.problem ? "builder-model-problem" : undefined },
      h("option", { value: "" }, `${usesChat ? "Same as This Chat" : "Your Default"}${known ? ` (${known})` : ""}`),
      models?.loadouts.map(item => h("option", { key: item.name, value: item.name },
        item.name === item.model ? item.name : `${item.name} (${item.model})`))),
    chat?.problem && loadout === null && h("p", { id: "builder-model-problem" }, `${chat.problem} Your default model is used instead.`));
}

export function QuestionForm({ store, panelId }) {
  const question = useStore(store).agent.questions[panelId];
  const [text, setText] = React.useState(""), [talking, setTalking] = React.useState(false);
  if (!question) return null;
  const id = `answer-${panelId}`, send = value => { store.answer(panelId, value.trim()); setText(""); };
  return h("form", { className: "question", onSubmit: event => { event.preventDefault(); if (text.trim()) send(text); } },
    h("label", { htmlFor: id }, question.text),
    question.choices.length > 0 && h("div", { className: "button-row" }, question.choices.map(choice =>
      h("button", { type: "button", key: choice, className: "secondary-button", onClick: () => send(choice) }, choice))),
    h("textarea", { id, rows: 2, maxLength: 2400, value: text, onChange: event => setText(event.target.value),
      placeholder: question.choices.length ? "Or answer in your own words." : "Leave out passwords and keys." }),
    h(Talk, { store, field: question.text, value: text, max: 2400, onChange: setText, onBusy: setTalking }),
    h("button", { type: "submit", className: "primary-button", disabled: talking || !text.trim() }, "Send Answer"));
}

/** What the agent is doing, in one line, and the two things to do about it. */
export function AgentStatus({ store, openAgent, idle = "" }) {
  const { agent, waiting, problem } = useStore(store);
  const line = store.status() || idle, working = agent.state === "working";
  return h("div", { className: `agent-status agent-status--${agent.state}` },
    h("p", { role: "status" }, line),
    problem && h("p", { role: "alert" }, problem),
    (working || waiting.length > 0) && h("div", { className: "button-row" },
      working && agent.session && h("button", { type: "button", className: "quiet-button", onClick: () => openAgent(agent.session) }, "Open Agent"),
      h("button", { type: "button", className: "quiet-button", onClick: () => store.stop(), "aria-label": "Stop the agent" }, "Stop")));
}

/** A name that is never saved empty: clearing it brings the old one back. */
export function NameInput({ value, onChange, ...more }) {
  const [draft, setDraft] = React.useState(null);
  return h("input", { maxLength: 80, ...more, value: draft ?? value,
    onChange: event => { setDraft(event.target.value); if (event.target.value.trim()) onChange(event.target.value); }, onBlur: () => setDraft(null) });
}

const small = (label, name, onClick, more = {}) => h("button", { type: "button", key: label, className: "quiet-button", "aria-label": name, onClick, ...more }, label);
const REFRESH = h("svg", { viewBox: "0 0 24 24", width: 14, height: 14, fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true },
  h("path", { d: "M3 12a9 9 0 0 1 15.5-6.2L21 8M21 3v5h-5M21 12a9 9 0 0 1-15.5 6.2L3 16M3 21v-5h5" }));

/** Next to a panel's title: refresh, or the sign that the agent is on it. */
function PanelRefresh({ store, panelId }) {
  const { design, doc } = useStore(store), panel = findPanel(design, panelId), state = store.panelState(panelId);
  if (!panel || ["editor", "notes"].includes(kindOf(panel))) return null;
  if (state === "waiting" || state === "working") return h("i", { className: "mc-working", role: "img", "aria-label": PANEL_STATES[state], title: PANEL_STATES[state] });
  const closed = panel.each && (!doc || doc.error);
  return h("button", { type: "button", className: "mc-refresh", "aria-label": `Refresh ${panel.title}`, disabled: Boolean(closed) || !panel.instruction.trim(),
    title: closed ? "Open a document first" : "Ask the agent to update this panel", onClick: () => store.ask([panelId]) }, REFRESH);
}

/** Under each panel: its question, its settings, and what the person can do with it. */
function PanelTools({ store, panelId, agents }) {
  const { design, editing, doc, library, chat } = useStore(store), panel = findPanel(design, panelId), state = store.panelState(panelId), open = editing === panelId;
  const [talking, setTalking] = React.useState(false);
  if (!panel) return null;
  const page = design.pages.find(item => item.panels.includes(panel)), columns = columnsOf(page), fresh = panel.title === NEW_PANEL && !panel.blocks.length && !panel.each;
  const { zone, panels } = columns.find(column => column.panels.includes(panel)) ?? columns[0], at = panels.indexOf(panel);
  // Typing is one step for Undo, not one for each letter.
  const change = (key, value) => store.edit(next => { findPanel(next, panelId)[key] = value; }, { undo: false });
  const move = (column, beforeId) => store.edit(next => { placePanel(next.pages.find(item => item.id === page.id), findPanel(next, panelId), column, beforeId); }, { tell: true });
  const busy = state === "waiting" || state === "working", written = panel.each && doc?.about.panels[panelId];
  return h("div", { className: "panel-tools" },
    state === "failed" && h("p", { className: "panel-state panel-state--failed" }, PANEL_STATES.failed),
    written && doc.sha && written.of !== doc.sha && h("p", { className: "panel-state" }, "Written before your last save."),
    h(QuestionForm, { store, panelId }),
    open && h("div", { className: "panel-settings" },
      h("label", { htmlFor: `purpose-${panelId}` }, "What should this panel do?"),
      h("textarea", { id: `purpose-${panelId}`, rows: 4, maxLength: MAX_PURPOSE, value: panel.instruction, placeholder: "Say it in your own words. For example: list all of my chapters here.",
        onChange: event => change("instruction", event.target.value) }),
      h(Talk, { store, field: "What should this panel do?", value: panel.instruction, max: MAX_PURPOSE, onChange: value => change("instruction", value), onBusy: setTalking }),
      agents && h("button", { type: "button", className: "primary-button", disabled: busy || talking || !panel.instruction.trim(), "aria-label": `Fill ${panel.title}`,
        onClick: () => { store.set({ editing: null }); store.ask([panelId]); } }, "Fill This Panel"),
      kindOf(panel) === "documents" && library?.folder && h("div", { className: "button-row" }, h("span", null, `Files from ${library.folder}`),
        library.chatFolder && small(`Use the ${library.chatFolder} Folder`, `Use the files from ${library.chatFolder}`, () => store.desk.useChat(chat))),
      !fresh && h(React.Fragment, null,
        h("label", { htmlFor: `name-${panelId}` }, "Name"),
        h(NameInput, { id: `name-${panelId}`, value: panel.title, onChange: value => change("title", value) })),
      h("div", { className: "button-row", role: "group", "aria-label": `Move ${panel.title}` }, h("span", null, "Move"),
        small("Up", `Move ${panel.title} up`, () => move(zone, panels[at - 1].id), { disabled: at < 1 }),
        small("Down", `Move ${panel.title} down`, () => move(zone, panels[at + 2]?.id), { disabled: at >= panels.length - 1 }),
        columns.length > 1 && columns.map(column => small({ left: "Left", main: columns.length > 2 ? "Center" : "Right", right: "Right" }[column.zone],
          `Move ${panel.title} to the ${{ left: "left", main: columns.length > 2 ? "center" : "right", right: "right" }[column.zone]}`,
          () => move(column.zone), { disabled: column.zone === zone })))),
    h("div", { className: "button-row" },
      small(open ? "Done" : "Change", `${open ? "Done with" : "Change"} ${panel.title}`, () => store.set({ editing: open ? null : panelId }), { "aria-expanded": open }),
      small("Hide", `Hide ${panel.title}`, () => store.edit(next => { findPanel(next, panelId).hidden = true; }, { tell: true }))));
}

/** The page with its panels alive, and the hidden ones to bring back. */
export function LivePage({ store, page, agents, ...view }) {
  const { design, doc } = useStore(store), hidden = page.panels.filter(panel => panel.hidden);
  const contentOf = panel => {
    if (!panel.each) return { blocks: panel.blocks, hint: panel.summary || panel.instruction };
    if (!doc || doc.error) return { blocks: [], hint: "Open a document, then refresh this." };
    return { blocks: doc.about.panels[panel.id]?.blocks ?? [], hint: `Nothing yet about ${doc.item.title}. Refresh to fill this.` };
  };
  return h(React.Fragment, null,
    h(PageView, { page, name: design.name, themeId: design.themeId, contentOf, store, hasEditor: page.panels.some(panel => !panel.hidden && kindOf(panel) === "editor"),
      head: agents ? panelId => h(PanelRefresh, { store, panelId }) : undefined, below: panelId => h(PanelTools, { store, panelId, agents }),
      onCheck: (panelId, block, item) => findPanel(design, panelId).each ? store.desk.tick(panelId, block, item) : store.tick(panelId, block, item), ...view }),
    hidden.length > 0 && h("div", { className: "hidden-panels", role: "group", "aria-label": "Hidden panels" }, h("span", null, "Hidden"), hidden.map(panel => h("button", {
      type: "button", key: panel.id, className: "secondary-button", "aria-label": `Show ${panel.title}`,
      onClick: () => store.edit(next => { findPanel(next, panel.id).hidden = false; }, { tell: true })
    }, `Show ${panel.title}`))));
}
