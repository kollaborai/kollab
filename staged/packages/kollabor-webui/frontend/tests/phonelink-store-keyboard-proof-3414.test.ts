import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const proof = readFileSync(new URL("./phonelink-store-keyboard-3319-browser-proof.mjs", import.meta.url), "utf8");
const storeBuilder = readFileSync(new URL("../scripts/build-store.mjs", import.meta.url), "utf8");

describe("PhoneLink store keyboard browser proof (#3414)", () => {
  it("builds the proof assets outside the source checkout", () => {
    expect(proof).toMatch(/mkdtemp/);
    expect(proof).toContain('"scripts/build-store.mjs"');
    expect(proof).toContain('"--outDir"');
    expect(proof).toContain("builtPhoneRoot");
    expect(proof).not.toContain('["run", "build:store"]');
    expect(storeBuilder).toMatch(/process\.argv\.indexOf\("--outDir"\)/);
    expect(storeBuilder).toMatch(/path\.resolve\(root, process\.argv\[outFlag \+ 1\]\)/);
  });

  it("stages empty, filled, and long-text composers with the keyboard open", () => {
    expect(proof).toContain('{ name: "empty", value: "" }');
    expect(proof).toContain('{ name: "filled", value:');
    expect(proof).toContain('{ name: "long-text", value:');
    expect(proof).toContain("await box.fill(state.value)");
    expect(proof).toContain("typing.bottom <= visibleEnd");
    expect(proof).toContain("typing.bar <= keyboardTop");
  });
});
