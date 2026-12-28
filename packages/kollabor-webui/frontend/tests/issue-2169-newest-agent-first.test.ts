import { describe, expect, it } from "vitest";
import { newestFirst } from "../src/components/shell/sidebar-order";

describe("phone agent order", () => {
  it("sorts within folders and preserves missing-time order", () => {
    const groups = [
      { folder: "a", rows: [{ key: "old", folder: "a", time: 1 }, { key: "none", folder: "a", time: null }, { key: "new", folder: "a", time: 3 }, { key: "also", folder: "a", time: null }] },
      { folder: "b", rows: [{ key: "b", folder: "b", time: 9 }] },
    ];
    expect(newestFirst(groups, row => row.time).map(group => group.rows.map(row => row.key))).toEqual([["new", "old", "none", "also"], ["b"]]);
    expect(groups[0].rows[0].key).toBe("old");
  });
});
