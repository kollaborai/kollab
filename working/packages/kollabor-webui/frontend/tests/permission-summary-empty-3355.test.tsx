// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { PermissionPromptData } from "../src/components/PermissionTool";

it("uses the tool row summary when a terminal request has no input", () => {
  const html = renderToStaticMarkup(<PermissionPromptData id="permission" data={{ tool_type: "terminal" }} />);
  expect(html).toContain("Permission required: Run Command");
});
