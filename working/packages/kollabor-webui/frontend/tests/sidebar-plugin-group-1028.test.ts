import { describe, expect, it } from "vitest";

import { buildLocalOrderRows, groupByFolder, groupCount, workspaceName } from "../src/components/shell/sidebar-order";

describe("plugin agents in the sidebar", () => {
  it("groups them under the plugin name, apart from their folder", () => {
    const rows = buildLocalOrderRows(
      [
        { session_id: "a", identity: "lapis", workspace: "/w/app" },
        { session_id: "b", identity: "ruby", workspace: "/w/app", plugin: "PR Chain" },
      ],
      [],
      [],
    );
    const groups = groupByFolder(rows, []);
    expect(groups.map((g) => [workspaceName(g.folder), groupCount(g.folder, g.rows.length)])).toEqual([
      ["app", "1"],
      ["PR Chain", "1 Agent Run"],
    ]);
    expect(groupCount(groups[1].folder, 2)).toBe("2 Agent Runs");
  });
});
