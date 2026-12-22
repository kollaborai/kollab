// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelForm, Session } from "../src/api";

vi.mock("../src/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "../src/components/panels/PanelHost";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

const configuration: PanelForm = {
  panel: "config",
  kind: "form",
  title: "Configuration",
  sections: [
    { id: "general", title: "General", fields: [{ path: "a", type: "text", label: "A", value: "" }] },
    { id: "code", title: "Code", fields: [{ path: "b", type: "text", label: "B", value: "" }] },
    { id: "voice", title: "Voice", fields: [{ path: "c", type: "text", label: "C", value: "" }] },
  ],
  actions: [{ id: "save", label: "Save", targets: ["local", "global"] }],
};

const session = {
  session_id: "settings-1676",
  workspace: "/work/project",
  profile: "default",
  model: "model",
  effort: "",
} as Session;

describe("Settings pages (#1676)", () => {
  async function mountSettings() {
    const api = {
      getPanel: vi.fn().mockResolvedValue(configuration),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(
        <PanelHost
          api={api}
          session={session}
          profiles={[]}
          open
          onOpenChange={() => {}}
          tab="configuration"
          onTabChange={() => {}}
          intent={null}
          onChanged={() => {}}
          onSessionUpdated={() => {}}
        />,
      );
    });
  }

  it("does not tint the settings content area", async () => {
    await mountSettings();
    expect(document.body.querySelectorAll(".mesh-backdrop")).toHaveLength(0);
  });

  it("keeps one accessible refresh icon in the header, with no body refresh text", async () => {
    await mountSettings();
    expect(document.body.querySelectorAll('button[aria-label="Refresh"]')).toHaveLength(1);
    expect([...document.body.querySelectorAll("button")].filter((button) => button.textContent?.trim() === "Refresh")).toHaveLength(0);
  });

  it("omits the subtitle below the App/Agent switch", async () => {
    await mountSettings();
    expect(document.body.textContent).not.toContain("Settings for this computer and every agent");
  });

  it("does not add a System Configuration heading", async () => {
    await mountSettings();
    expect(document.body.querySelector('h3')?.textContent).not.toBe("System Configuration");
  });
});
