import { createRoot } from "react-dom/client";
import { AddProviderDialog } from "../src/components/panels/AddProviderDialog";
import type { EngineApi } from "../src/api";
import "../src/styles.css";

let polls = 0;
const api = {
  panelAction: async (_session: string, _panel: string, action: string) => {
    if (action === "oauth_start") return { ok: true, panel: { context: { oauth_flow_id: "flow", user_code: "ABCD-EFGH", oauth_status: "waiting" } } };
    if (action === "oauth_poll") {
      if (++polls === 1) throw new TypeError("Failed to fetch"); // what a browser throws when the connection drops
      return { ok: true, panel: { context: { oauth_flow_id: "flow", oauth_status: "signed_in", oauth_message: "Signed in to ChatGPT." } } };
    }
    return { ok: true };
  },
} as unknown as EngineApi;
createRoot(document.getElementById("root")!).render(
  <AddProviderDialog api={api} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
);
