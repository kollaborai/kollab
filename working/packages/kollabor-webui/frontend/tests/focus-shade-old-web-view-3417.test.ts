import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

// #3417: in a box-shadow, web view 113 drops a color-mix() that holds a var() and paints the full text color, so typed
// text cannot be seen. A color that is mixed before, in a variable registered as a color, is right there too.
const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

it("mixes no color inside a shadow", () => {
  expect(css.match(/box-shadow:[^;]*color-mix\([^;]*var\([^;]*;/g)).toBeNull();
});

it("shades focus with a variable that is registered as a color", () => {
  expect(css).toMatch(/@property --focus-shade \{[^}]*syntax: "<color>";[^}]*inherits: false;[^}]*initial-value: transparent;/);
  expect(css.match(/--focus-shade: color-mix\(/g)).toHaveLength(2);
  expect(css.match(/box-shadow: inset 0 0 0 100vmax var\(--focus-shade\)/g)).toHaveLength(2);
});
