import { describe, expect, it } from "vitest";
import { humanizeToolName, summarizeToolCall } from "../src/utils/tool-summary";

describe("tool row labels for issue 2504", () => {
  it("keeps shell commands as written", () => {
    expect(
      summarizeToolCall("python -m unittest -v 2>&1 | tail -30"),
    ).toBe("python -m unittest -v 2>&1 | tail -30");
  });

  it("keeps file paths as written", () => {
    expect(summarizeToolCall("Read shop/cart.py")).toBe("Read shop/cart.py");
  });

  it("humanizes tool identifiers", () => {
    expect(humanizeToolName("hub_msg")).toBe("Hub Message");
    expect(humanizeToolName("mcp__kollab-hub__hub_reply")).toBe("Hub Reply");
    expect(humanizeToolName("web-search")).toBe("Web Search");
    expect(humanizeToolName("file_read")).toBe("Read File");
  });

  it("uses a fallback for empty tool names", () => {
    expect(humanizeToolName("")).toBe("Tool");
  });
});
