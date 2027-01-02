import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it } from "vitest";

import { SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { EMPTY_CONTRIBUTIONS, pluginRegistry, type PluginRecord } from "./registry";
import type { PluginRenderProps } from "./sdk";
import { PluginPage } from "./surfaces";

afterEach(() => pluginRegistry.reset());

function sessionOnPage(session?: Parameters<typeof PluginPage>[0]["session"]) {
  let seen: PluginRenderProps["session"];
  const render = (props: PluginRenderProps) => { seen = props.session; return null; };
  pluginRegistry.setListed(null);
  pluginRegistry.put({
    id: "hello", name: "Hello", status: "ready", error: null, retries: 0, k: { id: "hello" },
    entry: { id: "hello", name: "Hello", contributes: {} },
    contributions: { ...EMPTY_CONTRIBUTIONS, pages: [{ id: "main", title: "Main", tabs: [{ id: "one", label: "One", render }] }] },
  } as unknown as PluginRecord);
  renderToStaticMarkup(
    <SidebarProvider>
      <TooltipProvider><PluginPage pluginId="hello" pageId="main" onExit={() => {}} session={session} /></TooltipProvider>
    </SidebarProvider>,
  );
  return seen;
}

it("tells a plugin page which chat is open, and nothing else about it", () => {
  const chat = { session_id: "chat-1", workspace: null, name: "Lapis", identity: "lapis", profile: "openai-oauth", total_turns: 3 };
  expect(sessionOnPage(chat)).toEqual({ session_id: "chat-1", workspace: "", name: "Lapis", identity: "lapis" });
});

it("gives a page no chat when none is open", () => {
  expect(sessionOnPage()).toBeUndefined();
});
