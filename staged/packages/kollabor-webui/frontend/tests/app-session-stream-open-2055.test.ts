import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

describe("App session stream startup (#2055)", () => {
  it("skips the first open refresh and refreshes while a reconnected stream is open", async () => {
    const start = app.indexOf("const followEvents = async () => {");
    const end = app.indexOf("void followEvents();", start);
    expect(start).toBeGreaterThanOrEqual(0);
    expect(end).toBeGreaterThan(start);

    const controller = new AbortController();
    const refreshAfterEvent = vi.fn();
    const refreshCounts: number[] = [];
    const bindings = {
      activeId: "restored-session",
      controller,
      eventStreamOpenedRef: { current: false },
      refreshAfterEvent,
      resetEventActivity: vi.fn(),
      retryTimerRef: { current: null },
      setSupervisorEvents: vi.fn(),
      waitForRetry: async () => {},
      api: {
        async streamEvents(_id: string, _signal: AbortSignal, _onEvent: unknown, onOpen: () => void) {
          onOpen();
          // Record the refresh before the mock resolves the open stream.
          refreshCounts.push(refreshAfterEvent.mock.calls.length);
          if (refreshCounts.length === 2) controller.abort();
        },
      },
    };

    const followEvents = new Function(
      ...Object.keys(bindings),
      app.slice(start, end) + "\nreturn followEvents;",
    )(...Object.values(bindings)) as () => Promise<void>;
    await followEvents();

    expect(refreshCounts).toEqual([0, 1]);
  });
});
