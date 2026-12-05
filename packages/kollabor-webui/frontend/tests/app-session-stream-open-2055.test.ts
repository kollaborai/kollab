import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

describe("App session stream startup (#2055)", () => {
  it("defers stream-open refresh until a reconnect attempt completes", () => {
    const streamStart = app.indexOf("await api.streamEvents(activeId");
    const openStart = app.indexOf("() => {\n            // A reconnect", streamStart);
    const onOpen = app.slice(openStart, app.indexOf("});", openStart));
    const attemptEnd = app.indexOf("await waitForRetry(controller.signal, 50, retryTimerRef)", streamStart);
    const streamAttempt = app.slice(streamStart, attemptEnd);

    expect(onOpen).not.toContain("refreshAfterEvent");
    expect(onOpen).toContain("streamOpenedThisAttempt = true;");
    expect(streamAttempt).toMatch(
      /finally \{\s*if \(streamOpenedThisAttempt\) \{\s*if \(eventStreamOpenedRef\.current\) refreshAfterEvent\(\);\s*eventStreamOpenedRef\.current = true;\s*\}\s*\}/,
    );
  });
});
