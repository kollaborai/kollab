// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Session, SessionContext } from "@/api";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SessionContextMeter } from "@/components/shell/SessionContextMeter";
import { SessionPanel } from "@/components/shell/SessionPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const context = (overrides: Partial<SessionContext> = {}): SessionContext => ({
  used: 62_000,
  window: 200_000,
  hard_cap: 200_000,
  threshold: 150_000,
  threshold_source: "session",
  estimated: false,
  status: "idle",
  source: "daemon",
  enabled: true,
  ...overrides,
});

const session = {
  session_id: "s1",
  name: "chat",
  identity: "lapis",
  workspace: "/work",
  approval_mode: "default",
} as Session;

const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
};

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.matchMedia = (() => ({
    matches: false,
    media: "",
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

const row = () => host.querySelector<HTMLButtonElement>('button[aria-controls="session-context-card"]');
const compactButton = () =>
  [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    ["Compact Now", "Compacted"].includes(item.textContent?.trim() ?? ""),
  );
const slider = () => host.querySelector<HTMLElement>('[role="slider"]');

async function mountMeter(
  api: EngineApi,
  sessionId = "s1",
  refreshSignal = 0,
) {
  await act(async () => {
    root.render(
      <SessionContextMeter
        api={api}
        sessionId={sessionId}
        refreshSignal={refreshSignal}
      />,
    );
  });
  await act(async () => {});
}

describe("context meter refresh (#2106)", () => {
  it("refreshes on signal without hiding the last reading, and drops older answers", async () => {
    const oldRefresh = deferred<SessionContext>();
    const newestRefresh = deferred<SessionContext>();
    const api = {
      getSessionContext: vi.fn()
        .mockResolvedValueOnce(context())
        .mockReturnValueOnce(oldRefresh.promise)
        .mockReturnValueOnce(newestRefresh.promise),
    } as unknown as EngineApi;

    await mountMeter(api);
    expect(row()?.getAttribute("aria-label")).toBe("Context: 62k / 200k");
    await act(async () => row()?.click());
    expect(host.querySelector('[aria-label="Context"]')?.textContent).toContain(
      "62k / 200k · 31%",
    );
    await act(async () => mountMeter(api, "s1", 1));
    expect(row()?.getAttribute("aria-label")).toBe("Context: 62k / 200k");
    expect(host.querySelector('[aria-label="Context"]')?.textContent).toContain(
      "62k / 200k · 31%",
    );
    expect(host.textContent).not.toContain("Loading…");

    await act(async () => mountMeter(api, "s1", 2));
    await act(async () => newestRefresh.resolve(context({ used: 104_000 })));
    expect(row()?.getAttribute("aria-label")).toBe("Context: 104k / 200k");
    await act(async () => oldRefresh.resolve(context({ used: 88_000 })));
    expect(row()?.getAttribute("aria-label")).toBe("Context: 104k / 200k");

    const switched = deferred<SessionContext>();
    (api.getSessionContext as ReturnType<typeof vi.fn>).mockReturnValueOnce(switched.promise);
    await act(async () => mountMeter(api, "s2", 2));
    await act(async () => switched.resolve(context({ used: 190_000 })));
    expect(row()?.getAttribute("aria-label")).toBe("Context: 190k / 200k");
  });

  it("re-fetches after Compact Now and re-enables it on the next signal", async () => {
    const api = {
      getSessionContext: vi.fn()
        .mockResolvedValueOnce(context())
        .mockResolvedValueOnce(context({ used: 41_000 }))
        .mockResolvedValueOnce(context({ used: 52_000 })),
      compactSession: vi.fn(async () => ({ result: "Compacted" })),
    } as unknown as EngineApi;
    await mountMeter(api);
    await act(async () => row()?.click());
    await act(async () => compactButton()?.click());
    expect(api.getSessionContext).toHaveBeenCalledTimes(2);
    expect(row()?.getAttribute("aria-label")).toBe("Context: 41k / 200k");
    expect(compactButton()?.textContent?.trim()).toBe("Compacted");
    expect(compactButton()?.disabled).toBe(true);

    await act(async () => mountMeter(api, "s1", 1));
    expect(row()?.getAttribute("aria-label")).toBe("Context: 52k / 200k");
    expect(compactButton()?.textContent?.trim()).toBe("Compact Now");
    expect(compactButton()?.disabled).toBe(false);
  });

  it("keeps a keyed threshold while its save is pending, then accepts the next refresh", async () => {
    vi.useFakeTimers();
    const save = deferred<SessionContext>();
    const api = {
      getSessionContext: vi.fn()
        .mockResolvedValueOnce(context())
        .mockResolvedValueOnce(context({ threshold: 175_000 }))
        .mockResolvedValueOnce(context({ threshold: 175_000 })),
      setContextThreshold: vi.fn(() => save.promise),
    } as unknown as EngineApi;
    await mountMeter(api);
    await act(async () => row()?.click());
    await act(async () => {
      slider()?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    expect(slider()?.getAttribute("aria-valuenow")).toBe("155000");
    await act(async () => {
      vi.advanceTimersByTime(400);
      await Promise.resolve();
    });
    await act(async () => mountMeter(api, "s1", 1));
    expect(slider()?.getAttribute("aria-valuenow")).toBe("155000");

    await act(async () => save.resolve(context({ threshold: 155_000 })));
    expect(slider()?.getAttribute("aria-valuenow")).toBe("155000");
    await act(async () => mountMeter(api, "s1", 2));
    expect(slider()?.getAttribute("aria-valuenow")).toBe("175000");
  });

  it("does not reload MCP when only the approval mode changes", async () => {
    const getSessionMcp = vi.fn(async () => ({ servers: {} }));
    const listMcpServers = vi.fn(async () => ({ servers: {} }));
    const api = {
      getSessionContext: vi.fn(async () => context()),
      getSessionMcp,
      listMcpServers,
    } as unknown as EngineApi;
    const renderPanel = (currentSession: Session) => (
      <TooltipProvider>
        <SessionPanel
          api={api}
          session={currentSession}
          profiles={[]}
          pool={[]}
          onStatus={() => {}}
          onSessionUpdated={() => {}}
          onOpenSettings={() => {}}
          onHistoryCleared={async () => {}}
          view="chat"
          onViewChange={() => {}}
          sheetOpen={false}
          onSheetOpenChange={() => {}}
        />
      </TooltipProvider>
    );
    await act(async () => root.render(renderPanel(session)));
    await act(async () => {});
    getSessionMcp.mockClear();
    listMcpServers.mockClear();
    await act(async () => root.render(renderPanel({ ...session, approval_mode: "trust_all" } as Session)));
    await act(async () => {});
    expect(getSessionMcp).not.toHaveBeenCalled();
    expect(listMcpServers).not.toHaveBeenCalled();
  });
});
