// @vitest-environment jsdom
// Opening Records loads the history once (#2054).
//
// App bumps refreshSignal on every session event stream reconnect, so Records usually mounts with
// refreshSignal above zero. The view treated that value as a new signal and started a second full
// history load right after its first; the first was thrown away and the page sat on "Refreshing".
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "../src/api";
import { TrajectoryView } from "../src/components/trajectory/TrajectoryView";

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

function makeApi() {
  const getHistoryPage = vi.fn().mockResolvedValue({
    history: [{ role: "user", content: "hi", timestamp: "2026-12-01T00:00:00Z" }],
    start_index: 0,
    end_index: 1,
    has_more_older: false,
    older_cursor: null,
    has_more_newer: false,
    newer_cursor: null,
  });
  return {
    getHistoryPage,
    getHistory: vi.fn().mockResolvedValue({ history: [{ role: "user", content: "hi", timestamp: "2026-12-01T00:00:00Z" }] }),
    streamEvents: vi.fn(() => new Promise<void>(() => {})),
  } as unknown as EngineApi & {
    getHistoryPage: typeof getHistoryPage;
    getHistory: ReturnType<typeof vi.fn>;
  };
}

it("loads the history once when it mounts with a refresh signal already set", async () => {
  const api = makeApi();
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
  });
  expect(api.getHistoryPage).toHaveBeenCalledTimes(1);
  expect(api.getHistoryPage).toHaveBeenCalledWith("s1", expect.objectContaining({ limit: 50 }));
  expect(api.getHistory).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain("Refreshing");
});

it("opens no event stream of its own; App's stream drives refreshSignal", async () => {
  const api = makeApi();
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
  });
  expect(api.streamEvents).not.toHaveBeenCalled();
});

it("reloads once for each later refresh signal", async () => {
  const api = makeApi();
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
  });
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={4} />);
  });
  expect(api.getHistoryPage).toHaveBeenCalledTimes(2);
});

it("loads the new session once when the session changes", async () => {
  const api = makeApi();
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s1" refreshSignal={3} />);
  });
  await act(async () => {
    root.render(<TrajectoryView api={api} sessionId="s2" refreshSignal={3} />);
  });
  expect(api.getHistoryPage).toHaveBeenCalledTimes(2);
  expect(api.getHistoryPage).toHaveBeenLastCalledWith("s2", expect.objectContaining({ limit: 50 }));
});
