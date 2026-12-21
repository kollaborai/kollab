import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("uses a save icon for the dirty tab action", () => {
  const source = readFileSync("src/components/code/tab-bar.tsx", "utf8");
  const button = source.slice(source.indexOf('title="Save (Cmd+S)"'), source.indexOf("</button>", source.indexOf('title="Save (Cmd+S)"')));
  expect(button).not.toContain("ReceiveSquareFilled");
  expect(button).toContain("SaveAddFilled");
});
