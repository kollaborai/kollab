import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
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

  it("keys the mounted terminal view by session to prevent cross-agent state bleed", () => {
    const appSource = readFileSync(
      fileURLToPath(new URL("../src/App.tsx", import.meta.url)),
      "utf8",
    );
    expect(appSource).toContain(
      'key={`${session.session_id}:${session.device ?? ""}:${workspace}`}',
    );
  });

  it("keeps an explicit tab identity scoped to its session and workspace", () => {
    const tab = terminalIdentity("session-a", "/repo", "device-a|tab-1");
    expect(tab).not.toBe(terminalIdentity("session-b", "/repo", "device-a|tab-1"));
    expect(tab).not.toBe(terminalIdentity("session-a", "/other", "device-a|tab-1"));
    expect(tab).toBe(terminalIdentity("session-a", "/repo", "device-a|tab-1"));
  });
});
