// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PermissionPromptData } from "../src/components/PermissionTool";

function card(data: Record<string, unknown>) {
  return renderToStaticMarkup(<PermissionPromptData id="permission-1" data={data} />);
}

describe("approval details", () => {
  it("summarizes a terminal action, renders the command plainly and omits the default reason", () => {
    const html = card({ tool_type: "terminal", title: "terminal", command: "./publish", risk_reason: "Default risk for tool type 'terminal'" });
    expect(html).toContain("Permission required: Run · ./publish");
    expect(html).toContain("./publish");
    expect(html).not.toContain("Default risk for tool type");
    expect(html).not.toContain("{&quot;command&quot;");
  });
  it("keeps rule reasons and displays each input field", () => {
    const html = card({ tool_name: "write_file", input: { path: "café.txt", content: "hello" }, risk_reason: "Rule requires approval" });
    expect(html).toContain("Rule requires approval");
    expect(html).toContain("café.txt");
    expect(html).toContain("hello");
    expect(html).not.toContain("{&quot;path&quot;");
  });
});
