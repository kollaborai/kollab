import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");

describe("App session stream startup (#2055)", () => {
  it("does not refresh the session list on its first open, but does after later opens", () => {
    const streamStart = app.indexOf("await api.streamEvents(activeId");
    const openStart = app.indexOf("() => {\n            // A reconnect", streamStart);
    const onOpen = app.slice(openStart, app.indexOf("});", openStart));

    expect(onOpen).toMatch(
      /if \(eventStreamOpenedRef\.current\) \{\s*resetEventActivity\(\);\s*refreshAfterEvent\(\);\s*\} else \{\s*eventStreamOpenedRef\.current = true;\s*resetEventActivity\(\);\s*\}/,
    );
  });
});
