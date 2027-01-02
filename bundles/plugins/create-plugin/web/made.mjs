import React from "react";
import { PageEditor } from "./editor.mjs";
import { AgentStatus, LivePage, ModelPicker, useStore } from "./kit.mjs";

const h = React.createElement;

/** A plugin that Create Plugin made: the page as it was edited there, with its panels alive. */
export function MadeApp({ store, openAgent, chatId = null }) {
  const { design, past, problem, agents, pageId } = useStore(store);
  const [editing, setEditing] = React.useState(false);
  React.useEffect(() => { void store.open(); }, [store]);
  const ready = Boolean(design);
  React.useEffect(() => { if (ready) void store.listModels(chatId); }, [store, ready, chatId]);
  if (!design) return h("div", { className: "create-plugin-app" }, h("p", { role: problem ? "alert" : "status" }, problem ?? "Loading…"));
  const toggle = () => { store.set({ editing: null }); setEditing(!editing); };
  if (editing) return h("div", { className: "create-plugin-app" }, h(PageEditor, { store, openAgent, idle: "Drag Panel into the page and say what it should do. The layout saves by itself.",
    end: h("button", { type: "button", className: "primary-button", onClick: toggle }, "Done Editing") }));
  const page = design.pages.find(item => item.id === pageId) ?? design.pages[0];
  return h("div", { className: "create-plugin-app made-plugin" },
    h("div", { className: "page-toolbar" },
      h("div", { className: "page-tabs" }, design.pages.length > 1 && h("div", { role: "tablist", "aria-label": "Pages" }, design.pages.map(item => h("button", {
        type: "button", role: "tab", key: item.id, className: "page-tab", "aria-selected": item.id === page.id, onClick: () => store.set({ pageId: item.id })
      }, item.label)))),
      h("button", { type: "button", className: "quiet-button", disabled: !past.length, onClick: store.undo }, "Undo"),
      h("button", { type: "button", className: "quiet-button", onClick: toggle }, "Edit Layout"),
      agents && h(ModelPicker, { store })),
    agents ? h(AgentStatus, { store, openAgent }) : problem && h("p", { role: "alert" }, problem),
    h(LivePage, { store, page, agents }));
}
