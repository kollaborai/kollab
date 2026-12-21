import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

function saveButton(): string {
  const source = readFileSync("src/components/code/tab-bar.tsx", "utf8");
  const title = source.indexOf('title="Save (Cmd+S)"');
  return source.slice(source.lastIndexOf("<button", title), source.indexOf("</button>", title));
}

it("labels the dirty tab action with the word save instead of an icon", () => {
  const button = saveButton();
  expect(button).not.toMatch(/ReceiveSquareFilled|SaveAddFilled/);
  expect(button).toMatch(/>\s*save\s*$/);
});

it("shows the save action whenever the tab is dirty, in the highlight color", () => {
  const button = saveButton();
  expect(button).not.toContain("opacity-0");
  expect(button).toContain("text-highlight");
});
