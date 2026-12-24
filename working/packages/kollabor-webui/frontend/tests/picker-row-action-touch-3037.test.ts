import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components/panels/PickerList.tsx"),
  "utf8",
);

describe("panel row action touch target (#3037)", () => {
  it("is 44px tall when the pointer is coarse, like every other small button", () => {
    // Row actions (Knock Back, Allow, Block, Delete, ...) render size="xs": 24px on a phone otherwise.
    const block = /<Button\s+type="button"\s+size="xs"[\s\S]*?aria-label=\{`\$\{isArmed \? "Confirm" : label\} \$\{row\.label\}`\}/.exec(source);
    expect(block, "the row action button").not.toBeNull();
    expect(block?.[0]).toContain("pointer-coarse:min-h-11");
  });
});
