import { describe, expect, it } from "vitest";

import { terminalIdentity } from "../src/components/terminal/use-terminal-ws-connection";

describe("terminal persistence (#2255)", () => {
  it("keeps terminal identities isolated by session and workspace", () => {
    const identities = [
      terminalIdentity("session-a", "/repo"),
      terminalIdentity("session-b", "/repo"),
      terminalIdentity("session-a", "/other"),
      terminalIdentity("session-b", "/other"),
    ];

    expect(new Set(identities).size).toBe(4);
  });

  it("keeps an explicit tab identity scoped to its session and workspace", () => {
    const tab = terminalIdentity("session-a", "/repo", "device-a|tab-1");
    expect(tab).not.toBe(terminalIdentity("session-b", "/repo", "device-a|tab-1"));
    expect(tab).not.toBe(terminalIdentity("session-a", "/other", "device-a|tab-1"));
    expect(tab).toBe(terminalIdentity("session-a", "/repo", "device-a|tab-1"));
  });
});
