// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelPicker, Session } from "@/api";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "@/components/panels/PanelHost";

let host: HTMLDivElement;
let root: Root;

const session = { session_id: "issuer-a", workspace: "/work" } satisfies Session;

const networkPanel = (): PanelPicker => ({
  panel: "connect",
  kind: "picker",
  title: "Network",
  rows: [],
  row_actions: [],
  toolbar_actions: [{ id: "knocks", label: "Knocks" }],
});

const knocksPanel = (rows: PanelPicker["rows"] = []): PanelPicker => ({
  panel: "connect-knocks",
  kind: "picker",
  title: "Knocks",
  rows,
  row_actions: [{ id: "knock_back", label: "Knock Back" }],
  toolbar_actions: [],
});

function makeApi() {
  return {
    getPanel: vi.fn(async (_sessionId: string, name: string) =>
      name === "connect-knocks" ? knocksPanel() : networkPanel()),
    panelAction: vi.fn(async (_sessionId: string, _name: string, action: string) =>
      action === "knocks"
        ? { ok: true, panel: knocksPanel() }
        : { ok: true, panel: networkPanel() }),
  };
}

async function render(api: ReturnType<typeof makeApi>) {
  await act(async () => {
    root.render(
      <PanelHost
        api={api as unknown as EngineApi}
        session={session}
        profiles={[]}
        open
        onOpenChange={() => {}}
        tab="network"
        onTabChange={() => {}}
        intent={null}
        onChanged={() => {}}
        onSessionUpdated={() => {}}
      />,
    );
  });
  await act(async () => {});
}

async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

async function click(label: string) {
  const button = [...document.querySelectorAll<HTMLButtonElement>("button")]
    .find((item) => item.textContent?.trim() === label);
  if (!button) throw new Error(`Missing button: ${label}`);
  button.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  await act(async () => button.click());
  await act(async () => {});
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("Network Knocks refresh (#3037)", () => {
  it("shows a ringing row that arrives while the Knocks view stays open", async () => {
    const api = makeApi();
    await render(api);
    await click("Knocks");
    expect(document.body.textContent).not.toContain("ringing-device");

    api.getPanel.mockResolvedValue(knocksPanel([{ id: "ring-1", label: "ringing-device" }]));
    await advance(2000);

    expect(api.getPanel).toHaveBeenCalledWith("issuer-a", "connect-knocks");
    expect(document.body.textContent).toContain("ringing-device");
  });
});
