// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import type { PanelPicker } from "@/api";
import { NetworkPanel, type NetworkSection } from "@/components/panels/NetworkPanel";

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

it("keeps the fourth Network tab selected and focused while its panel opens", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  function NetworkFixture() {
    const [section, setSection] = useState<NetworkSection>("overview");
    const [busy, setBusy] = useState(false);
    return (
      <NetworkPanel
        panel={panel}
        rootPanel={rootPanel}
        section={section}
        draft={{}}
        errors={{}}
        busy={busy}
        showRequests={false}
        devices={<span>Devices panel</span>}
        onSectionChange={(next) => {
          if (busy) return;
          if (next === "knocks") setBusy(true);
          else setSection(next);
        }}
        onDraftChange={() => {}}
        onRowAction={() => {}}
        onToolbarAction={() => {}}
        onControlChange={() => {}}
      />
    );
  }

  try {
    await act(async () => root.render(<NetworkFixture />));
    const tabs = [...host.querySelectorAll<HTMLElement>('[role="tab"]')];
    await act(async () => tabs[0].focus());
    for (let index = 0; index < 3; index += 1) {
      await act(async () => {
        document.activeElement!.dispatchEvent(
          new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }),
        );
      });
    }

    expect.soft(document.activeElement).toBe(tabs[3]);
    expect.soft(tabs[3].getAttribute("aria-selected")).toBe("true");
  } finally {
    await act(async () => root.unmount());
    host.remove();
  }
});
