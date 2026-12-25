import { describe, expect, it } from "vitest";
import { humanizeToolName, summarizeToolCall } from "../src/utils/tool-summary";

describe("tool titles", () => {
  it("preserves command lines and harness titles as written", () => {
    expect(
      summarizeToolCall("python -m unittest -v 2>&1 | tail -30"),
    ).toBe("python -m unittest -v 2>&1 | tail -30");
    expect(
      summarizeToolCall("Read shop/cart.py", JSON.stringify({ path: "shop/cart.py" })),
    ).toBe("Read shop/cart.py");
  });

  it("continues to humanize bare tool identifiers", () => {
    expect(humanizeToolName("web-search")).toBe("Web Search");
    expect(humanizeToolName("hub_msg")).toBe("Hub Message");
    expect(humanizeToolName("hub_reply")).toBe("Hub Reply");
  });
});
