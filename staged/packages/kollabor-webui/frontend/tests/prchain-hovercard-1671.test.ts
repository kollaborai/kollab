import { describe, expect, it } from "vitest";
import { MENU_CARDS } from "../src/components/shell/MenuHoverCard";

describe("old PR Chain reader leftovers (#1671)", () => {
  it("has no hover card for the removed built-in PR Chain menu", () => {
    expect(Object.keys(MENU_CARDS)).not.toContain("prChain");
  });
});
