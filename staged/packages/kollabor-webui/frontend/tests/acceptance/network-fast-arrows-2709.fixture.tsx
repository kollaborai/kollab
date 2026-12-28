import { useState } from "react";
import { createRoot } from "react-dom/client";
import type { PanelPicker } from "@/api";
import { NetworkPanel, type NetworkSection } from "@/components/panels/NetworkPanel";
import "../../src/styles.css";

const rootPanel = {
  panel: "connect",
  kind: "picker",
  rows: [],
  controls: [],
  toolbar_actions: [{ id: "new_code" }, { id: "knocks" }],
} as unknown as PanelPicker;

const panel = {
  panel: "connect",
  kind: "picker",
  rows: [],
  controls: [],
  toolbar_actions: [],
} as unknown as PanelPicker;

function NetworkProof() {
  const [section, setSection] = useState<NetworkSection>("overview");
  return (
    <main className="min-h-screen bg-background p-4 text-foreground">
      <h1 className="mb-4 text-lg font-semibold">Settings / Network</h1>
      <NetworkPanel
        panel={panel}
        rootPanel={rootPanel}
        section={section}
        draft={{}}
        errors={{}}
        busy={false}
        showRequests={false}
        devices={<span>Devices panel</span>}
        onSectionChange={setSection}
        onDraftChange={() => {}}
        onRowAction={() => {}}
        onToolbarAction={() => {}}
        onControlChange={() => {}}
      />
    </main>
  );
}

createRoot(document.querySelector("#root")!).render(<NetworkProof />);
