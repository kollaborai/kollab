import React from "react";
import templateModel from "./templates.json" with { type: "json" };
import { AgentStatus, LivePage, NameInput, useStore } from "./kit.mjs";
import { columnsOf, placePanel } from "./renderer.mjs";
import { allPanels, findPanel, NEW_PANEL } from "./store.mjs";

// The editor for a page's layout. Create Plugin builds with it, and a made plugin opens it with Edit Layout.
const h = React.createElement;
const DRAG_TYPE = "application/x-create-plugin-item";
// The engine refuses a bigger plugin (python/panel_engine.py, clean_design).
const MAX_PAGES = 12;
const MAX_PANELS = 50;
export const { templates: TEMPLATES, themes: THEMES } = templateModel;
const GRIDS = [["focus", "1 Column"], ["split", "2 Columns"], ["triad", "3 Columns"]];


export const freshPanel = (source, id, zone) => ({ id, title: source.title, zone, summary: source.summary, instruction: source.instruction, blocks: [], hidden: false, each: false });

const unusedId = (prefix, taken) => {
  let number = 1;
  while (taken.has(`${prefix}-${number}`)) number += 1;
  return `${prefix}-${number}`;
};

const startDrag = (event, value) => {
  event.dataTransfer?.setData(DRAG_TYPE, value);
  event.dataTransfer?.setData("text/plain", value);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "copyMove";
};

/** The one thing to build with. It is dragged to where the panel goes; a click puts one at the end of the wide column. */
function PanelIcon({ full, onAdd }) {
  return h("button", { type: "button", className: "panel-icon", disabled: full, draggable: !full, onDragStart: event => startDrag(event, "new"), onClick: () => onAdd(),
    title: full ? `A page holds up to ${MAX_PANELS} panels` : "Drag this to where you want a panel" },
    h("svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true },
      h("rect", { x: 3, y: 3, width: 18, height: 18, rx: 2 }), h("path", { d: "M12 8v8M8 12h8" })), "Panel");
}

/** The page of the plugin itself. Panels are grabbed and dropped right where they will be. */
function PageCanvas({ store, page, agents, bar, onDrop }) {
  const [over, setOver] = React.useState(null); // where the dragged panel would land: a column and the panel after it
  React.useEffect(() => {
    // Leaving the page, or letting go anywhere, takes the mark away. The page's own events never get this far.
    const clear = () => setOver(null);
    document.addEventListener("dragover", clear);
    document.addEventListener("dragend", clear);
    return () => { document.removeEventListener("dragover", clear); document.removeEventListener("dragend", clear); };
  }, []);
  const spot = (event, panelId) => {
    const column = columnsOf(page).find(item => item.panels.some(panel => panel.id === panelId));
    const box = event.currentTarget.getBoundingClientRect(), at = column.panels.findIndex(panel => panel.id === panelId);
    return { zone: column.zone, before: event.clientY < box.top + box.height / 2 ? panelId : column.panels[at + 1]?.id ?? null };
  };
  const aim = (event, next) => {
    event.preventDefault();
    event.stopPropagation();
    if (over?.zone !== next.zone || over.before !== next.before) setOver(next);
  };
  const drop = (event, { zone, before }) => {
    event.preventDefault();
    event.stopPropagation();
    setOver(null);
    onDrop(event.dataTransfer?.getData(DRAG_TYPE) || event.dataTransfer?.getData("text/plain") || "", zone, before);
  };
  return h(LivePage, { store, page, agents, bar, everyColumn: true,
    // A panel is grabbed by its title, so that the text in it can still be selected.
    headProps: panelId => ({ draggable: true, onDragStart: event => {
      startDrag(event, `panel:${panelId}`);
      event.dataTransfer?.setDragImage?.(event.currentTarget.parentElement, 16, 16);
    } }),
    panelProps: panelId => ({
      className: over?.before === panelId ? "is-next" : "",
      onDragEnter: event => aim(event, spot(event, panelId)), onDragOver: event => aim(event, spot(event, panelId)), onDrop: event => drop(event, spot(event, panelId))
    }),
    zoneProps: zone => ({
      className: `${over?.zone === zone ? "is-over" : ""} ${over?.zone === zone && !over.before ? "is-last" : ""}`,
      onDragEnter: event => aim(event, { zone, before: null }), onDragOver: event => aim(event, { zone, before: null }),
      onDrop: event => drop(event, { zone, before: null })
    }) });
}

/** The toolbar and the page under it. `nameField` is where the plugin gets its name; `end` closes the toolbar. */
export function PageEditor({ store, openAgent, idle = "", nameField = null, end = null }) {
  const { design, past, future, problem, pageId, agents } = useStore(store);
  const page = design.pages.find(item => item.id === pageId) ?? design.pages[0], full = page.panels.length >= MAX_PANELS;
  const onPage = change => (next => change(next.pages.find(item => item.id === page.id), next));
  const addPanel = (column = "main", beforeId = null) => {
    if (full) return;
    const id = unusedId("panel", new Set(allPanels(design).map(panel => panel.id)));
    store.edit(onPage(target => placePanel(target, freshPanel({ title: NEW_PANEL, summary: "", instruction: "" }, id, column), column, beforeId)));
    store.set({ editing: id });
  };
  const drop = (value, column, beforeId) => {
    if (value === "new") return addPanel(column, beforeId);
    const id = value.startsWith("panel:") && value.slice(6);
    if (id && id !== beforeId && findPanel(design, id)) store.edit(onPage(target => {
      const before = JSON.stringify(target.panels);
      placePanel(target, target.panels.find(panel => panel.id === id), column, beforeId);
      return JSON.stringify(target.panels) !== before;
    }), { tell: true });
  };
  const addPage = () => {
    const id = unusedId("page", new Set(design.pages.map(item => item.id)));
    store.edit(next => { next.pages.push({ id, label: `Page ${next.pages.length + 1}`, grid: "triad", panels: [] }); }, { tell: true });
    store.set({ pageId: id, editing: null });
  };

  return h("section", { className: "page-editor", "aria-label": "Page editor" },
    h("div", { className: "page-toolbar" },
      agents && h(PanelIcon, { full, onAdd: addPanel }),
      h("div", { className: "page-tabs" },
        h("div", { role: "tablist", "aria-label": "Plugin pages" }, design.pages.map(item => h("button", {
          type: "button", role: "tab", key: item.id, "aria-selected": item.id === page.id, className: "page-tab",
          onClick: () => store.set({ pageId: item.id })
        }, item.label))),
        h("button", { type: "button", className: "quiet-button", disabled: design.pages.length >= MAX_PAGES,
          title: design.pages.length >= MAX_PAGES ? `A plugin holds up to ${MAX_PAGES} pages` : undefined, onClick: addPage }, "Add Page"),
        design.pages.length > 1 && h("button", { type: "button", className: "quiet-button", onClick: () => store.edit(next => {
          next.pages = next.pages.filter(item => item.id !== page.id);
        }, { tell: true }) }, "Remove Page")),
      h("div", { className: "button-row", role: "group", "aria-label": "Page columns" }, GRIDS.map(([grid, label]) => h("button", {
        type: "button", key: grid, className: "quiet-button", "aria-pressed": page.grid === grid,
        onClick: () => store.edit(onPage(target => { if (target.grid === grid) return false; target.grid = grid; }), { tell: true })
      }, label))),
      h("div", { className: "button-row", role: "group", "aria-label": "Bar color" }, THEMES.map(theme => h("button", {
        type: "button", key: theme.id, className: "theme-option", "data-theme": theme.id, title: theme.name, "aria-pressed": theme.id === design.themeId,
        "aria-label": `Choose bar color ${theme.name}`,
        onClick: () => store.edit(next => { if (next.themeId === theme.id) return false; next.themeId = theme.id; }, { tell: true })
      }, h("i", { "aria-hidden": true })))),
      h("div", { className: "button-row", role: "group", "aria-label": "Undo and redo" },
        h("button", { type: "button", className: "quiet-button", onClick: store.undo, disabled: !past.length, "aria-label": "Undo layout change", title: "Undo the last change to the layout" }, "Undo"),
        h("button", { type: "button", className: "quiet-button", onClick: store.redo, disabled: !future.length, "aria-label": "Redo layout change", title: "Redo the last change to the layout" }, "Redo")),
      end),
    agents ? h(AgentStatus, { store, openAgent, idle }) : problem && h("p", { role: "alert" }, problem),
    h(PageCanvas, { store, page, agents, onDrop: drop, bar: h(React.Fragment, null,
      nameField ?? h("strong", null, design.name),
      h(NameInput, { key: page.id, className: "bar-page", "aria-label": "Page name", value: page.label, onChange: value => store.edit(onPage(target => { target.label = value; }), { undo: false }) })) }));
}
