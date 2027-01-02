import React from "react";
import { definePlugin } from "@kollab/plugin";
import { CreatePluginApp, startDesign } from "./creator.mjs";
import { MadeApp } from "./made.mjs";
import { PanelStore } from "./store.mjs";
import "./style.css";

const h = React.createElement;

// This file is also the page of every plugin that Create Plugin makes: same drawing, same agent, another design.
export default definePlugin(async k => {
  const openAgent = session => k.agents.open(session);
  if (k.id.replace(/@dev$/, "") === "create-plugin") {
    const store = new PanelStore({ api: k.api, name: k.id, first: startDesign, tellMs: 2500, storage: window.localStorage, Dictate: k.Dictate });
    const addMade = ({ id, filesSha256 }) => window.dispatchEvent(new CustomEvent("kollab:add-made-plugin", { detail: { id, filesSha256 } }));
    k.menu("workspace-menu");
    k.page({ id: "workspace", title: "Create Plugin", tabs: [{ id: "builder", label: "Builder",
      render: ({ session }) => h(CreatePluginApp, { store, api: k.api, openAgent, addMade, chatId: session?.session_id ?? null }) }] });
    return;
  }
  const store = new PanelStore({ api: k.api, name: k.id, storage: window.localStorage, Dictate: k.Dictate });
  const { design } = await k.api.get("design");
  k.menu("workspace-menu");
  k.page({ id: "workspace", title: design.name, tabs: [{ id: "workspace", label: design.name,
    render: ({ session }) => h(MadeApp, { store, openAgent, chatId: session?.session_id ?? null }) }] });
});
