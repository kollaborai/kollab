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

  // A transparent field must show focus another way: the field itself (`focus-visible:bg-[`) or a wrapper
  // that opens just before it (`focus-within:bg-` within 2500 characters above the field). Checked per field.
  it("every transparent text field has a focus shade on itself or on the wrapper right above it", () => {
    const transparent = /(?<![\w:-])bg-transparent(?![\w-])/;
    const offenders: string[] = [];
    for (const file of tsxFiles("src")) {
      const source = read(file);
      for (const match of source.matchAll(/<(?:input|textarea|ComposerPrimitive\.Input)\b[\s\S]*?\/>/g)) {
        if (!transparent.test(match[0])) continue;
        const above = source.slice(Math.max(0, (match.index ?? 0) - 2500), match.index);
        if (!/focus-visible:bg-\[/.test(match[0]) && !/focus-within:bg-/.test(above)) {
          offenders.push(`${file}:${source.slice(0, match.index).split("\n").length}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });
  it("the model search box is inset with margin and shades on focus", () => {
    const picker = read("src/components/shell/ModelPicker.tsx");
    expect(picker).toMatch(/<label className="[^"]*\bm-2\b[^"]*\brounded-lg\b[^"]*focus-within:bg-\[color-mix\(in_oklab,var\(--foreground\)_var\(--focus-shade-strength\)/);
    expect(picker).toMatch(/<label className="[^"]*\bpointer-coarse:h-11\b/);
  });
});
