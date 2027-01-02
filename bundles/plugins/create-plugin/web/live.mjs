import React from "react";
import { documentKey } from "./desk.mjs";

// The panels that do something: a list of documents, the editor for the one that is open, and notes.
const h = React.createElement;
export const useStore = store => React.useSyncExternalStore(store.subscribe, store.getState, store.getState);

/**
 * What the page around the panels adds: `store` for the live panels, `head(panelId)` next to a title, `below(panelId)` under a
 * panel, and `onCheck` to save a tick. The maker also passes `headProps`, `panelProps` and `zoneProps`, which let it drag panels.
 */
export const PanelContext = React.createContext({});

/** Kollab's microphone for a text field: what the person says comes after what is there. An older Kollab has none. */
export function Talk({ store, field, value, max, onChange, onBusy }) {
  const [cut, setCut] = React.useState(false), now = React.useRef(value);
  now.current = value;
  if (!store.Dictate) return null;
  return h(React.Fragment, null,
    h(store.Dictate, { field, onBusy, onText: said => { const text = `${now.current.trimEnd()}${now.current.trim() ? " " : ""}${said}`; setCut(text.length > max); onChange(text.slice(0, max)); } }),
    cut && h("p", { role: "alert" }, "That was more than fits here, so the end is missing."));
}

export function Documents({ props }) {
  const { store } = React.useContext(PanelContext), { doc, library, chat } = useStore(store);
  const files = library && new Set(library.files), missing = item => files && !files.has(item.file);
  return h("div", { className: "mc-documents" },
    h("ul", null, props.items.map(item => { const key = documentKey(item); return h("li", { key }, h("button", {
      type: "button", "aria-current": doc?.key === key || undefined, disabled: Boolean(missing(item)), onClick: () => store.desk.open(item)
    }, item.title, missing(item) ? h("small", null, "Not in this folder") : store.desk.unsaved(key) && h("small", null, "Not saved"))); })),
    library?.chatFolder && props.items.some(missing) && h("button", { type: "button", className: "secondary-button", onClick: () => store.desk.useChat(chat) }, `Look in ${library.chatFolder}`),
    library && !library.folder && h("p", { className: "mc-hint" }, "Open a chat that works in the folder with these files, then come back here."));
}

export function Editor() {
  const { store } = React.useContext(PanelContext), { doc } = useStore(store), { desk } = store;
  if (!doc) return h("p", { className: "mc-hint mc-editor-empty" }, "Click a document in the list and it opens here.");
  if (doc.error) return h("p", { role: "alert" }, doc.error);
  const changed = doc.text !== doc.saved, button = (label, onClick, disabled, className = "quiet-button") => h("button", { type: "button", className, onClick, disabled }, label);
  const keys = event => {
    if (!(event.metaKey || event.ctrlKey) || event.altKey) return;
    const key = event.key.toLowerCase(), act = key === "s" ? () => desk.save() : key === "z" ? (event.shiftKey ? desk.redo : desk.undo) : key === "y" ? desk.redo : null;
    if (act) { event.preventDefault(); act(); }
  };
  return h("div", { className: "mc-editor" },
    h("div", { className: "mc-editor__bar" },
      h("strong", null, doc.item.title),
      h("span", { role: "status" }, doc.busy === "opening" ? "Opening…" : doc.busy === "saving" ? "Saving…" : changed ? "Not saved" : "Saved"),
      h("div", { className: "button-row" },
        button("Undo", desk.undo, !doc.past.length), button("Redo", desk.redo, !doc.future.length),
        button("Save", () => desk.save(), !changed || Boolean(doc.busy), "primary-button"))),
    doc.problem && h("div", { role: "alert", className: "mc-editor__problem" }, h("p", null, doc.problem),
      doc.conflict && h("div", { className: "button-row" }, button("Save Mine", () => desk.save(true), false, "secondary-button"), button("Show the File", () => desk.takeFile(), false, "secondary-button"))),
    h("textarea", { "aria-label": `Text of ${doc.item.title}`, value: doc.text, disabled: doc.busy === "opening", spellCheck: true, rows: 24,
      onChange: event => desk.type(event.target.value), onKeyDown: keys }));
}

export function Notes({ props }) {
  const { store, hasEditor } = React.useContext(PanelContext), { doc, general } = useStore(store);
  const about = hasEditor ? doc?.about : general;
  if (hasEditor && (!doc || doc.error)) return h("p", { className: "mc-hint" }, "Open a document to write notes on it.");
  const value = about?.notes[props.panelId] ?? "", write = text => store.desk.note(props.panelId, text, hasEditor ? doc.item : null);
  return h(React.Fragment, null,
    h("textarea", { className: "mc-notes", "aria-label": props.title, rows: 5, maxLength: 20000, placeholder: "Write here.", value, onChange: event => write(event.target.value) }),
    h(Talk, { store, field: props.title, value, max: 20000, onChange: write }));
}
