// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { SessionKnocks } from "@/components/shell/SessionKnocks";
import { TooltipProvider } from "@/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const knocks = { address: "", domain: "kollabor.ai", mode: "everyone", online: true, ringing: [], calls: [], missed: [], expected: [], blocked: [], contacts: [] };
let host: HTMLDivElement;
let root: Root;
let hidden = false;

beforeEach(() => {
  vi.useFakeTimers();
  hidden = false;
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (hidden ? "hidden" : "visible") });
  window.matchMedia = (() => ({ matches: false, media: "", onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("the Knocks card refreshes only while it can be seen (#3075)", () => {
  it("stops reading while the tab is hidden and reads again when it shows", async () => {
    const getPanel = vi.fn(async () => ({ knocks }));
    const api = { getPanel } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionKnocks api={api} sessionId="s1" counts={{ ringing: 0, missed: 0 }} />
        </TooltipProvider>,
      );
    });
    await act(async () => {
      (host.querySelector('button[aria-controls="session-knocks-card"]') as HTMLButtonElement).click();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    const open = getPanel.mock.calls.length;
    expect(open).toBeGreaterThanOrEqual(2);

    hidden = true;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(getPanel.mock.calls.length).toBe(open);

    hidden = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(getPanel.mock.calls.length).toBe(open + 1);
  });
});
