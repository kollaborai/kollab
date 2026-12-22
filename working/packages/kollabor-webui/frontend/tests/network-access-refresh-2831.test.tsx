// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelPicker, Session } from "@/api";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "@/components/panels/PanelHost";

let host: HTMLDivElement;
let root: Root;

const session = (id: string): Session => ({ session_id: id, workspace: "/work" });
const networkPanel = (rows: PanelPicker["rows"] = []): PanelPicker => ({
  panel: "connect",
  kind: "picker",
  title: "Network",
  rows,
  row_actions: [{ id: "approve", label: "Accept" }, { id: "reject", label: "Reject", confirm: true }],
  toolbar_actions: [{ id: "new_code", label: "New Join Code" }],
});

function makeApi() {
  const api = {
    getPanel: vi.fn(async () => networkPanel()),
    panelAction: vi.fn(async (_sessionId: string, _name: string, action: string) =>
      action === "new_code"
        ? { ok: true, panel: networkPanel(), reveal: { label: "Join code", value: "join-2831", expires_at: Math.floor(Date.now() / 1000) + 60 } }
        : { ok: true, panel: networkPanel() }),
  };
  return api;
}

async function render(api: ReturnType<typeof makeApi>, current = session("issuer-a")) {
  await act(async () => {
    root.render(
      <PanelHost
        api={api as unknown as EngineApi}
        session={current}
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

async function click(label: string) {
  const button = [...document.querySelectorAll<HTMLButtonElement>("button")]
    .find((item) => item.textContent?.trim() === label || item.getAttribute("aria-label") === label);
  if (!button) throw new Error(`Missing button: ${label}`);
  button.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  await act(async () => button.click());
  await act(async () => {});
}

async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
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

describe("Network Access pending request refresh (#2831)", () => {
  it("shows later issuer requests without hiding the code, and polls only while Access is visible", async () => {
    const api = makeApi();
    let reads = 0;
    api.getPanel.mockImplementation(async () => {
      reads += 1;
      return networkPanel(reads > 1 ? [{ id: "request-1", label: "joining-device" }] : []);
    });
    await render(api);
    expect(api.getPanel).toHaveBeenCalled();
    await click("Access");
    await click("New Join Code");
    expect(document.body.textContent).toContain("join-2831");
    const beforePolling = api.getPanel.mock.calls.length;

    await advance(2500);
    expect(api.getPanel.mock.calls.length).toBeGreaterThan(beforePolling);
    expect(document.body.textContent).toContain("joining-device");
    expect([...document.querySelectorAll("button")].some((button) => button.textContent?.trim() === "Accept")).toBe(true);
    expect(document.body.textContent).toContain("join-2831");

    await click("Overview");
    const whileHidden = api.getPanel.mock.calls.length;
    await advance(5000);
    expect(api.getPanel).toHaveBeenCalledTimes(whileHidden);
  });

  it("ignores a pending Access response after switching issuer sessions", async () => {
    const api = makeApi();
    let resolveOld!: (panel: PanelPicker) => void;
    api.getPanel.mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve; }));
    await render(api);
    await render(api, session("issuer-b"));
    await act(async () => {});
    resolveOld(networkPanel([{ id: "old-request", label: "old-issuer-device" }]));
    await act(async () => {});

    expect(document.body.textContent).not.toContain("old-issuer-device");
    expect(api.getPanel.mock.calls.some(([id]) => id === "issuer-b")).toBe(true);
  });
});
