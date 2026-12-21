import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

describe("composer focus shade (#3046)", () => {
  const css = read("src/styles.css");
  const globalShade = css.indexOf(":focus-visible:not(html, body, dialog");
  const optOut = css.search(/\.aui-composer-root\s+\.aui-composer-input:focus-visible\s*\{[^}]*box-shadow:\s*none\s*!important/);

  it("keeps the global focus shade for other controls", () => {
    expect(globalShade).toBeGreaterThan(-1);
  });

  it("does not paint the global focus shade on the composer's borderless input", () => {
    expect(optOut).toBeGreaterThan(globalShade);
  });

  it("shows composer focus by shading the whole rounded shell instead", () => {
    const thread = read("src/components/assistant-ui/thread.tsx");
    expect(thread).toMatch(/data-slot="aui_composer-shell"[\s\S]{0,400}focus-within:bg-/);
  });
});
