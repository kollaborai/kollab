// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, HistoryPage, HistoryMessage } from "../src/api";
import { TrajectoryView } from "../src/components/trajectory/TrajectoryView";
import { projectTrajectory } from "../src/components/trajectory/trajectory-records";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

function page(history: HistoryMessage[], start: number, older: string | null = null): HistoryPage {
  return {
    history,
    start_index: start,
    end_index: start + history.length,
    has_more_older: older !== null,
    older_cursor: older,
    has_more_newer: false,
    newer_cursor: null,
  };
}

function message(content: string): HistoryMessage {
  return { role: "user", content, timestamp: `2026-12-01T00:00:${content.padStart(2, "0")}Z` };
}

function makeApi(getHistoryPage: EngineApi["getHistoryPage"]) {
  return {
    getHistoryPage,
    getHistory: vi.fn(),
    streamEvents: vi.fn(() => new Promise<void>(() => {})),
  } as unknown as EngineApi;
}

describe("TrajectoryView history loading (#2054)", () => {
  it("loads one bounded page on mount with an existing refresh signal and opens no extra event stream", async () => {
    const api = makeApi(vi.fn().mockResolvedValue(page([message("latest")], 4)));
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
    });

    expect(api.getHistoryPage).toHaveBeenCalledTimes(1);
    expect(api.getHistoryPage).toHaveBeenCalledWith("s1", expect.objectContaining({ limit: 50 }));
    expect(api.getHistory).not.toHaveBeenCalled();
    expect(api.streamEvents).not.toHaveBeenCalled();
    expect(host.textContent).toContain("1 of 1 records");
  });

  it("handles each later refresh signal with one clean reload", async () => {
    const getHistoryPage = vi.fn().mockResolvedValue(page([message("latest")], 4));
    const api = makeApi(getHistoryPage);
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
    });
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={4} />);
    });

    expect(getHistoryPage).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain("1 of 1 records");
    expect(host.textContent).not.toContain("Refreshing");
  });

  it("aborts the in-flight history request when unmounted", async () => {
    let requestSignal: AbortSignal | undefined;
    const api = makeApi(vi.fn((_sessionId, options) => {
      requestSignal = options?.signal;
      return new Promise<HistoryPage>(() => {});
    }));
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" />);
    });
    act(() => root.unmount());

    expect(requestSignal).toBeInstanceOf(AbortSignal);
    expect(requestSignal?.aborted).toBe(true);
  });

  it("loads earlier history by cursor and prepends it without duplicates", async () => {
    const getHistoryPage = vi.fn()
      .mockResolvedValueOnce(page([message("newer")], 1, "cursor-older"))
      .mockResolvedValueOnce(page([message("older"), message("newer")], 0))
      .mockResolvedValueOnce(page([message("newer"), message("latest")], 1, "cursor-older"));
    const api = makeApi(getHistoryPage);
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" />);
    });
    const loadEarlier = [...host.querySelectorAll("button")].find((button) =>
      button.textContent?.toLowerCase().includes("load earlier"),
    );
    expect(loadEarlier).toBeTruthy();
    await act(async () => loadEarlier!.click());

    expect(getHistoryPage).toHaveBeenNthCalledWith(2, "s1", expect.objectContaining({
      limit: 50,
      before: "cursor-older",
    }));
    expect(host.textContent).toContain("2 of 2 records");
    const rows = [...host.querySelectorAll("[data-record-id]")].map((row) => row.textContent ?? "");
    expect(rows.findIndex((text) => text.includes("older"))).toBeLessThan(
      rows.findIndex((text) => text.includes("newer")),
    );
    await act(async () => {
      root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={1} />);
    });
    expect(host.textContent).toContain("3 of 3 records");
    expect(getHistoryPage).toHaveBeenCalledTimes(3);
  });

  it("keeps successful tool output out of the error count", () => {
    const records = projectTrajectory([{
      role: "tool",
      content: "ok",
      timestamp: "2026-12-01T00:00:00Z",
      metadata: { tool_call_id: "call-1", tool_name: "terminal", is_error: false, success: true },
    }]);
    expect(records[0]?.isError).toBe(false);
  });
});
