import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const source = readFileSync(resolve(__dirname, "../src/components/prompts/PromptsPage.tsx"), "utf8");

describe("Prompts empty section pane follows the design (#2038)", () => {
  it("shows the pick-a-section hint as plain text, not inside the editor box", () => {
    expect(source).toContain('!selected && "bg-transparent px-0 font-sans text-sm focus-visible:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),transparent)] md:text-sm"');
  });
});
