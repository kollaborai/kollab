import React from "react";
import { freshPanel, PageEditor, TEMPLATES } from "./editor.mjs";
import { ModelPicker, useStore } from "./kit.mjs";
import { allPanels } from "./store.mjs";

const h = React.createElement;
const templateFor = id => TEMPLATES.find(template => template.id === id) ?? TEMPLATES[0];
const freshPages = template => template.pages.map(page => ({ id: page.id, label: page.label, grid: page.grid,
  panels: page.panels.map(panel => freshPanel(panel, panel.id, panel.zone)) }));

export function startDesign(templateId = TEMPLATES[0].id) {
  const template = templateFor(templateId);
  return { version: 1, name: "", templateId: template.id, themeId: template.defaultTheme, pages: freshPages(template), applied: null };
}

function Gallery({ selectedId, onSelect, picker }) {
  return h("section", { className: "creator-gallery", "aria-labelledby": "gallery-title" },
    h("div", { className: "gallery-head" }, h("h2", { id: "gallery-title" }, "Start From a Template"), picker),
    h("div", { className: "template-grid" }, TEMPLATES.map(template => h("button", {
      type: "button", className: "template-card", key: template.id, onClick: () => onSelect(template.id),
      "aria-pressed": template.id === selectedId, "aria-label": `Choose template ${template.name}`
    },
      h("strong", null, template.name),
      h("span", null, template.description),
      h("small", null, template.pages[0].panels.map(panel => panel.title).join(" · "))
    )))
  );
}

const count = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;

function MakePlugin({ store, api, design, name, addMade }) {
  const { made, includeAgents = true, agent, waiting } = useStore(store);
  const busy = waiting.length > 0 || (agent.state === "working" && agent.fill.length > 0);
  // Taking in an answer that changed nothing does not make a new plugin out of the same design.
  const current = JSON.stringify([{ ...design, name, applied: null }, includeAgents]);
  const mine = made?.design === current ? made : null;
  const make = async () => {
    store.set({ made: { design: current, state: "working" } });
    try { store.set({ made: { design: current, state: "done", receipt: await api.post("made", { design: { ...design, name }, includeAgents }) } }); }
    catch (error) { store.set({ made: { design: current, state: "failed", message: error.message } }); }
  };
  return h("section", { className: "creator-export", "aria-label": "Make the plugin" },
    h("div", { className: "export-row" },
      h("div", null, h("h2", null, `Make ${name}`),
        h("p", null, `${count(design.pages.length, "page")} and ${count(allPanels(design).filter(panel => !panel.hidden).length, "panel")}, exactly as above, with what they show now and your notes.`)),
      h("button", { type: "button", className: "primary-button", disabled: busy || mine?.state === "working" || mine?.state === "done", onClick: make },
        mine?.state === "working" ? "Making It…" : "Make Plugin")),
    h("label", { className: "check-row" },
      h("input", { type: "checkbox", checked: includeAgents, onChange: event => store.set({ includeAgents: event.target.checked }) }),
      h("span", null, "Let its panels ask an agent for updates",
        h("small", null, includeAgents ? "Kollab asks you to allow this when the plugin is added." : "Without this the plugin needs no permissions."))),
    busy && h("p", null, "The agent is still filling panels."),
    mine?.state === "failed" && h("p", { role: "alert" }, mine.message),
    mine?.state === "done" && h("div", { className: "export-result", role: "status" },
      h("strong", null, `${mine.receipt.name} is made`),
      h("p", null, "Add it to Kollab to use it. You see what it may do first."),
      h("button", { type: "button", className: "primary-button", onClick: () => addMade(mine.receipt) }, "Add to Kollab"))
  );
}

export function CreatePluginApp({ store, api, openAgent, addMade, chatId = null }) {
  const { design, problem } = useStore(store);
  React.useEffect(() => { void store.open(); }, [store]);
  React.useEffect(() => { void store.listModels(chatId); }, [store, chatId]);
  if (!design) return h("div", { className: "create-plugin-app" }, h("p", { role: problem ? "alert" : "status" }, problem ?? "Loading…"));

  const name = design.name.trim() || templateFor(design.templateId).name;
  const chooseTemplate = templateId => {
    store.edit(next => { Object.assign(next, { ...startDesign(templateId), name: next.name, applied: next.applied }); });
    store.set({ pageId: null, editing: null, doc: null });
    store.ask(allPanels(store.getState().design).map(panel => panel.id));
  };
  return h("div", { className: "create-plugin-app" },
    h(Gallery, { selectedId: design.templateId, onSelect: chooseTemplate, picker: h(ModelPicker, { store }) }),
    h(PageEditor, { store, openAgent, idle: "Pick a template, or drag Panel into the page and say what it should do.",
      nameField: h("input", { className: "bar-name", "aria-label": "Plugin name", maxLength: 80, value: design.name, placeholder: templateFor(design.templateId).name,
        onChange: event => store.edit(next => { next.name = event.target.value; }, { undo: false }) }) }),
    h(MakePlugin, { store, api, design, name, addMade })
  );
}
