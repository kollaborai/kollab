import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

function saveButton(): string {
  const source = readFileSync("src/components/code/tab-bar.tsx", "utf8");
  const title = source.indexOf('title="Save (Cmd+S)"');
  return source.slice(source.lastIndexOf("<button", title), source.indexOf("</button>", title));
}

it("renders the dirty tab action with the save glyph", () => {
  const button = saveButton();
  expect(button).toContain("SaveAddFilled");
  expect(button).not.toContain("ReceiveSquareFilled");
  expect(button).not.toMatch(/>\s*save\s*$/);
});

it("shows the save action whenever the tab is dirty, in the highlight color", () => {
  const button = saveButton();
  expect(button).not.toContain("opacity-0");
  expect(button).toContain("text-highlight");
});

function closeButton(): string {
  const source = readFileSync("src/components/code/tab-bar.tsx", "utf8");
  const label = source.indexOf('aria-label="Close tab"');
  return source.slice(source.lastIndexOf("<button", label), source.indexOf("</button>", label));
}

it("gives the tab's save action a touch-size target on coarse pointers", () => {
  expect(saveButton()).toContain("pointer-coarse:min-h-11");
});

it("shows the close button on coarse pointers, where there is no hover, at touch size", () => {
  const button = closeButton();
  expect(button).toContain("pointer-coarse:opacity-60");
  expect(button).toContain("pointer-coarse:min-h-11");
  expect(button).toContain("pointer-coarse:min-w-11");
});

it("gives the save button a full 44 px touch width too", () => {
  const bar = readFileSync("src/components/code/tab-bar.tsx", "utf8");
  const save = bar.slice(bar.indexOf('title="Save (Cmd+S)"') - 600, bar.indexOf('title="Save (Cmd+S)"'));
  expect(save).toContain("pointer-coarse:min-w-11");
});
