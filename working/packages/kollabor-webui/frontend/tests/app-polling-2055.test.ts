import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

function between(start: string, end: string): string {
  const from = app.indexOf(start);
  const to = app.indexOf(end, from + start.length);
  if (from < 0 || to < 0) throw new Error(`App.tsx section not found: ${start}`);
  return app.slice(from, to);
}

describe("App session polling (#2055)", () => {
  it("keeps profile fetching out of the session list and routine polling", () => {
    const sessions = between("const loadSessions = useCallback", "const loadProfiles =");
    const polling = between("const pollTimerRef = { current: null as number | null };", "// A page served from an older");

    expect(sessions).toContain("api.listSessions(signal)");
    expect(sessions).not.toContain("listProfiles");
    expect(polling).not.toContain("listProfiles");
  });

  it("delays the first poll, skips hidden tabs, and backs off after failures", () => {
    const polling = between("const pollTimerRef = { current: null as number | null };", "// A page served from an older");

    expect(polling.indexOf("await waitPollDelay(delayMs)")).toBeLessThan(
      polling.indexOf("while (!controller.signal.aborted)"),
    );
    expect(polling).toContain('document.visibilityState !== "hidden"');
    expect(polling).toContain("Math.min(delayMs * 2, 30_000)");
    expect(polling).toContain("loadSessions(controller.signal)");
  });

  it("coalesces a burst of session events into one refresh", () => {
    const events = between(
      "// The trajectory view reloads on refreshSignal",
      "const poll = async () => {",
    );

    expect(events).toContain("refreshTimer !== null");
    expect(events).toContain("window.setTimeout");
    expect(events).toContain("}, 200);");
    expect(events).toContain("loadSessions(controller.signal)");
  });
});
