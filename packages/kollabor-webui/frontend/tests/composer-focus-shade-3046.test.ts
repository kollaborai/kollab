import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

const tsxFiles = (dir: string): string[] =>
  readdirSync(new URL(`../${dir}`, import.meta.url), { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return tsxFiles(path);
    return entry.name.endsWith(".tsx") ? [path] : [];
  });

describe("focus shade on text fields with no surface of their own (#3046)", () => {
  const css = read("src/styles.css");
  const globalShade = css.indexOf(":focus-visible:not(html, body, dialog");
  const optOut = css.search(/:is\(input,\s*textarea\)\.bg-transparent:focus-visible\s*\{[^}]*box-shadow:\s*none\s*!important/);

  it("keeps the global focus shade for other controls", () => {
    expect(globalShade).toBeGreaterThan(-1);
  });

  it("paints no shade on a transparent text field, after the global rule", () => {
    expect(optOut).toBeGreaterThan(globalShade);
  });

  it("does not raise the global rule's specificity", () => {
    expect(css).not.toMatch(/:focus-visible:not\([^)]*bg-transparent/);
  });

  it("shades the composer's whole shell on focus with the shared focus strength", () => {
    const thread = read("src/components/assistant-ui/thread.tsx");
    expect(thread).toMatch(/data-slot="aui_composer-shell"[\s\S]{0,400}focus-within:bg-\[color-mix\(in_oklab,var\(--foreground\)_var\(--focus-shade-strength\)/);
  });

  // A transparent field must show focus another way: its wrapper (`focus-within:`) or the field itself
  // (`focus-visible:bg-`). Counted per file: each such field needs one of them.
  it("every transparent text field has a focus shade on itself or its wrapper", () => {
    const transparent = /(?<![\w:-])bg-transparent(?![\w-])/;
    const offenders = tsxFiles("src").filter((file) => {
      const source = read(file);
      const fields = source.match(/<(?:input|textarea|ComposerPrimitive\.Input)\b[\s\S]*?\/>/g) ?? [];
      const needed = fields.filter((field) => transparent.test(field)).length;
      const shades = (source.match(/focus-within:bg-|focus-visible:bg-\[/g) ?? []).length;
      return needed > 0 && shades < needed;
    });
    expect(offenders).toEqual([]);
  });
});
