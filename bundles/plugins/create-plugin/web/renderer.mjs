import React from "react";
import { defineCatalog } from "@json-render/core";
import { schema } from "@json-render/react/schema";
import { defineRegistry, JSONUIProvider, Renderer } from "@json-render/react";
import { z } from "zod";
import { Documents, Editor, Notes, PanelContext } from "./live.mjs";

const h = React.createElement;
const text = z.string();

// The one catalog: the preview in Create Plugin and every plugin it makes draw from it.
// `clean_blocks` in python/panel_engine.py lets the same kinds of content through.
export const catalog = defineCatalog(schema, {
  components: {
    Workspace: { props: z.object({}), slots: ["default"], description: "A page: one to three columns." },
    Zone: { props: z.object({ zone: z.enum(["left", "main", "right"]) }), slots: ["default"], description: "One column of stacked panels. The main one is wide." },
    Panel: { props: z.object({ panelId: text, title: text }), slots: ["default"], description: "A titled panel." },
    Heading: { props: z.object({ text }), description: "A heading inside a panel." },
    Text: { props: z.object({ text }), description: "Plain text; it is never read as markup." },
    Hint: { props: z.object({ text }), description: "What an empty panel is for." },
    List: { props: z.object({ items: z.array(text) }), description: "A list." },
    Checklist: {
      props: z.object({ panelId: text, block: z.number(), items: z.array(z.object({ text, done: z.boolean() })) }),
      description: "Things to tick off."
    },
    Table: { props: z.object({ columns: z.array(text), rows: z.array(z.array(text)) }), description: "A table." },
    Documents: {
      props: z.object({ items: z.array(z.object({ title: text, file: text, heading: text.nullable(), nth: z.number() })) }),
      description: "Documents of the open chat's folder. A click opens one in the editor."
    },
    Editor: { props: z.object({}), description: "The open document, with Save, Undo and Redo." },
    Notes: { props: z.object({ panelId: text, title: text }), description: "A place where the person writes." }
  },
  actions: {}
});

export const { registry } = defineRegistry(catalog, {
  components: {
    Workspace: ({ children }) => h("div", { className: "mc-grid" }, children),
    Zone: function Zone({ props, children }) {
      const { zoneProps } = React.useContext(PanelContext);
      const { className = "", ...more } = zoneProps?.(props.zone) ?? {};
      return h("div", { ...more, className: `mc-zone mc-zone--${props.zone} ${className}`, "data-zone": props.zone }, children);
    },
    Panel: function Panel({ props, children }) {
      const { head, below, headProps, panelProps } = React.useContext(PanelContext);
      const { className = "", ...more } = panelProps?.(props.panelId) ?? {};
      return h("section", { ...more, className: `mc-panel ${className}`, "data-panel-id": props.panelId, "aria-label": props.title },
        h("header", headProps?.(props.panelId), h("h4", null, props.title), head?.(props.panelId)), children, below?.(props.panelId));
    },
    Heading: ({ props }) => h("h5", null, props.text),
    Text: ({ props }) => h("p", { className: "mc-text" }, props.text),
    Hint: ({ props }) => h("p", { className: "mc-hint" }, props.text),
    List: ({ props }) => h("ul", null, props.items.map((item, index) => h("li", { key: index }, item))),
    Checklist: function Checklist({ props }) {
      const { onCheck } = React.useContext(PanelContext);
      return h("ul", { className: "mc-checklist" }, props.items.map((item, index) => h("li", { key: index },
        h("label", null,
          h("input", { type: "checkbox", checked: item.done, disabled: !onCheck, onChange: () => onCheck(props.panelId, props.block, index) }),
          h("span", null, item.text)))));
    },
    Table: ({ props }) => h("div", { className: "mc-table", tabIndex: 0, role: "group", "aria-label": props.columns.join(", ") }, h("table", null,
      h("thead", null, h("tr", null, props.columns.map((column, index) => h("th", { key: index, scope: "col" }, column)))),
      h("tbody", null, props.rows.map((row, index) => h("tr", { key: index }, row.map((cell, column) => h("td", { key: column }, cell))))))),
    Documents, Editor, Notes
  }
});

const BLOCKS = {
  heading: ({ text }) => ({ type: "Heading", props: { text } }),
  text: ({ text }) => ({ type: "Text", props: { text } }),
  list: ({ items }) => ({ type: "List", props: { items } }),
  checklist: ({ items }, panelId, block) => ({ type: "Checklist", props: { panelId, block, items } }),
  table: ({ columns, rows }) => ({ type: "Table", props: { columns, rows } }),
  documents: ({ items }) => ({ type: "Documents", props: { items } }),
  editor: () => ({ type: "Editor", props: {} }),
  notes: (_block, panelId, _at, title) => ({ type: "Notes", props: { panelId, title } })
};
export const shownPanels = page => page.panels.filter(panel => !panel.hidden);

// Every zone has a column in every layout, so going from three columns to one and back moves nothing for good.
const COLUMNS = { focus: { main: ["left", "main", "right"] }, split: { left: ["left"], main: ["main", "right"] }, triad: { left: ["left"], main: ["main"], right: ["right"] } };

/** The columns of a page, left to right, with the panels each one shows. */
export const columnsOf = page => Object.entries(COLUMNS[page.grid]).map(([zone, zones]) => ({
  zone, panels: zones.flatMap(item => shownPanels(page).filter(panel => panel.zone === item))
}));

/** Puts a panel into a column, before another one or at the end. */
export function placePanel(page, panel, column, beforeId = null) {
  page.panels = page.panels.filter(item => item.id !== panel.id);
  const rest = columnsOf(page).find(item => item.zone === column).panels;
  panel.zone = (rest.find(item => item.id === beforeId) ?? rest.at(-1))?.zone ?? column;
  const at = page.panels.findIndex(item => item.id === beforeId);
  page.panels.splice(at < 0 ? page.panels.length : at, 0, panel);
}

const asDesigned = panel => ({ blocks: panel.blocks, hint: panel.summary });

/**
 * The json-render tree of one page. `everyColumn` keeps the empty ones, to drop panels into. `contentOf` says what a panel
 * shows right now, which for a panel about the open document is not in the design.
 */
export function pageSpec(page, everyColumn = false, contentOf = asDesigned) {
  const elements = {}, zones = [];
  for (const { zone, panels } of columnsOf(page)) {
    if (!panels.length && !everyColumn) continue;
    zones.push(`zone-${zone}`);
    elements[`zone-${zone}`] = { type: "Zone", props: { zone }, children: panels.map(panel => `panel-${panel.id}`) };
    for (const panel of panels) {
      const { blocks, hint } = contentOf(panel);
      const parts = blocks.length ? blocks.map((block, index) => BLOCKS[block.type](block, panel.id, index, panel.title))
        : hint ? [{ type: "Hint", props: { text: hint } }] : [];
      elements[`panel-${panel.id}`] = { type: "Panel", props: { panelId: panel.id, title: panel.title }, children: parts.map((_, index) => `block-${panel.id}-${index}`) };
      // Agents like to repeat the title that is already on top.
      if (blocks[0]?.type === "heading" && blocks[0].text.trim().toLowerCase() === panel.title.trim().toLowerCase()) elements[`panel-${panel.id}`].children.shift();
      parts.forEach((part, index) => { elements[`block-${panel.id}-${index}`] = { ...part, children: [] }; });
    }
  }
  return { root: "workspace", elements: { workspace: { type: "Workspace", props: {}, children: zones }, ...elements } };
}

/** One page of the plugin. The maker edits this very page; a made plugin shows it. `bar` replaces the names on top. */
export function PageView({ page, name, themeId, bar, everyColumn = false, contentOf, ...extras }) {
  return h("div", { className: "mc-page", "data-theme": themeId },
    h("div", { className: "mc-bar" }, bar ?? h(React.Fragment, null, h("strong", null, name), h("span", null, page.label))),
    everyColumn || shownPanels(page).length
      ? h(PanelContext.Provider, { value: extras }, h(JSONUIProvider, { registry }, h(Renderer, { spec: pageSpec(page, everyColumn, contentOf), registry })))
      : h("p", { className: "mc-empty" }, "Every panel on this page is hidden."));
}
