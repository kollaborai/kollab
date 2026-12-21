import { createRoot } from "react-dom/client";
import { AddProviderDialog } from "../src/components/panels/AddProviderDialog";
import "../src/styles.css";

const api = {
  panelAction: async (_session: string, _panel: string, action: string) => {
    if (action === "oauth_start") {
      return {
        ok: true,
        panel: { context: {
          oauth_flow_id: "flow",
          user_code: "ABCD-EFGH",
          oauth_status: "waiting",
          oauth_message: "Waiting for sign-in…",
        } },
      };
    }
    if (action === "oauth_poll") {
      return {
        ok: false,
        message: "Network error while signing in. Retrying…",
        panel: { context: {
          oauth_flow_id: "flow",
          user_code: "ABCD-EFGH",
          oauth_status: "network_error",
          oauth_message: "Network error while signing in. Retrying…",
        } },
      };
    }
    return { ok: true };
  },
} as any;

createRoot(document.getElementById("root")!).render(
  <AddProviderDialog api={api} profiles={[]} open onOpenChange={() => {}} onSaved={() => {}} />,
);
