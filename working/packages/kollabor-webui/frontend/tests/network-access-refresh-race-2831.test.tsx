// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelPicker, Session } from "@/api";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "@/components/panels/PanelHost";

let host: HTMLDivElement;
let root: Root;

const pendingPanel = (pending: boolean): PanelPicker => ({
  panel: "connect",
  kind: "picker",
  title: "Network",
  rows: pending ? [{ id: "request-1", label: "joining-device" }] : [],
  row_actions: [{ id: "approve", label: "Accept" }, { id: "reject", label: "Reject", confirm: true }],
  toolbar_actions: [{ id: "new_code", label: "New Join Code" }],
});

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

describe("Network Access refresh decision race (#2831)", () => {
  it("does not restore a request from a refresh that began before Accept", async () => {
    let resolveRefresh!: (panel: PanelPicker) => void;
    let reads = 0;
    const api = {
      getPanel: vi.fn(async () => {
        reads += 1;
        if (reads === 1) return pendingPanel(true);
        return new Promise<PanelPicker>((resolve) => { resolveRefresh = resolve; });
      }),
      panelAction: vi.fn(async () => ({ ok: true, panel: pendingPanel(false) })),
    };

    await act(async () => {
      root.render(
        <PanelHost
          api={api as unknown as EngineApi}
          session={{ session_id: "issuer-a" } as Session}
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
    const access = [...document.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.trim() === "Access");
    if (!access) throw new Error("Missing Access section");
    access.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
    await act(async () => access.click());
    await act(async () => {});
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(resolveRefresh).toBeTypeOf("function");

    const accept = [...document.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.trim() === "Accept");
    if (!accept) throw new Error("Missing Accept action");
    await act(async () => accept.click());
    await act(async () => {});
    resolveRefresh(pendingPanel(true));
    await act(async () => {});

    expect(api.panelAction).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).not.toContain("joining-device");
  });
});
