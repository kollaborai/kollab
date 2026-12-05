// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";

import type { EngineApi } from "@/api";
import { PanelDialogSurface } from "@/components/panels/PanelDialogSurface";
import { Dialog } from "@/components/ui/dialog";
import { SetupGuide } from "@/setup/SetupGuide";

const api = {
  listProfiles: async () => ({
    profiles: [{ name: "default", provider: "openai" }],
    active: "default",
  }),
  listSessions: async () => ({ network: { live: false, remote: [], networks: [] } }),
  listAgentPool: async () => ({ agents: [] }),
} as unknown as EngineApi;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "network", dismissed: false }));
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  localStorage.clear();
});

function Harness() {
  const [guideOpen, setGuideOpen] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  return (
    <>
      <SetupGuide
        api={api}
        open={guideOpen}
        onOpenChange={setGuideOpen}
        onOpenSettings={(tab) => {
          expect(tab).toBe("network");
          setSettingsOpen(true);
        }}
        onStartSession={() => undefined}
      />
      <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
        <PanelDialogSurface>Network settings</PanelDialogSurface>
      </Dialog>
    </>
  );
}

it("keeps the next setup step open while Settings mounts", async () => {
  await act(async () => root.render(<Harness />));
  const next = document.body.querySelector<HTMLButtonElement>('[data-testid="setup-guide-next"]');
  expect(next).not.toBeNull();

  await act(async () => {
    next!.click();
  });

  expect(document.body.querySelector('[data-testid="setup-step-agent"]')).not.toBeNull();
  expect(document.body.querySelector('[data-slot="dialog-content"]')).not.toBeNull();
  expect(document.body.querySelectorAll('[data-slot="dialog-content"]')).toHaveLength(2);
});
