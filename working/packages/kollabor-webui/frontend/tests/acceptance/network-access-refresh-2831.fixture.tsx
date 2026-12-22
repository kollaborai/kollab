import { createRoot } from "react-dom/client";
import "../../src/styles.css";
import { PanelHost } from "@/components/panels/PanelHost";
import type { EngineApi, PanelPicker, Session } from "@/api";

const panel = (rows: PanelPicker["rows"] = []): PanelPicker => ({
  panel: "connect",
  kind: "picker",
  title: "Network",
  summary: [{ label: "Network", value: "Studio" }],
  rows,
  row_actions: [{ id: "approve", label: "Accept" }, { id: "reject", label: "Reject", confirm: true }],
  toolbar_actions: [{ id: "new_code", label: "New Join Code" }],
});

let reads = 0;
const api = {
  getPanel: async () => {
    reads += 1;
    return panel(reads > 1 ? [{ id: "join-2831", label: "New device · laptop" }] : []);
  },
  panelAction: async () => ({
    ok: true,
    panel: panel(),
    reveal: { label: "Join code", value: "SAMPLE-CODE", expires_at: Math.floor(Date.now() / 1000) + 60 },
  }),
};

createRoot(document.querySelector("#root")!).render(
  <PanelHost
    api={api as unknown as EngineApi}
    session={{ session_id: "issuer", workspace: "/work" } as Session}
    profiles={[]}
    open
    onOpenChange={() => {}}
    tab="network"
    onTabChange={() => {}}
    intent={{ action: "new_code", nonce: 1 }}
    onChanged={() => {}}
    onSessionUpdated={() => {}}
  />,
);
