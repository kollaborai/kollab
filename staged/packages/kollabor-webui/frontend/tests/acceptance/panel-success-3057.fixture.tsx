import { createRoot } from "react-dom/client";
import "../../src/styles.css";
import { PanelHost } from "@/components/panels/PanelHost";
import type { EngineApi, PanelPicker, Session } from "@/api";

const panel: PanelPicker = {
  panel: "connect", kind: "picker", title: "Network",
  rows: [{ id: "device", label: "New device · laptop" }],
  row_actions: [{ id: "approve", label: "Accept" }],
};
const api = {
  getPanel: async () => panel,
  panelAction: async () => ({ ok: true, message: "Device can now message", panel }),
};
createRoot(document.querySelector("#root")!).render(
  <PanelHost api={api as unknown as EngineApi} session={{ session_id: "issuer", workspace: "/work" } as Session}
    profiles={[]} open onOpenChange={() => {}} tab="network" onTabChange={() => {}} intent={null}
    onChanged={() => {}} onSessionUpdated={() => {}} />,
);
