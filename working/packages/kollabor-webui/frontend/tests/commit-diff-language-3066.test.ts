import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { DIFF_TOKENIZER, editorThemeColors } from "@/components/code/editor-theme";

const tokenFor = (line: string) => DIFF_TOKENIZER.tokenizer.root.find(([pattern]) => pattern.test(line))?.[1];

it("tokenizes every kind of patch line, headers before added and removed", () => {
  expect(tokenFor("diff --git a/x.ts b/x.ts")).toBe("diff.header");
  expect(tokenFor("--- a/x.ts")).toBe("diff.header");
  expect(tokenFor("+++ b/x.ts")).toBe("diff.header");
  expect(tokenFor("@@ -1,3 +1,4 @@ fn")).toBe("diff.hunk");
  expect(tokenFor("+const added = 1;")).toBe("diff.added");
  expect(tokenFor("-const removed = 1;")).toBe("diff.removed");
  expect(tokenFor(" unchanged context")).toBeUndefined();
});

it("colors added and removed lines from the theme palette in both modes", () => {
  for (const dark of [true, false]) {
    const rules = editorThemeColors(dark, { background: "#000000", foreground: "#ffffff", added: "#00ff00", removed: "#ff0000" }).rules;
    const color = (token: string) => rules.find((rule) => rule.token === token)?.foreground;
    expect(color("diff.added")).toBe("#00ff00");
    expect(color("diff.removed")).toBe("#ff0000");
    expect(color("diff.hunk")).toBeTruthy();
  }
});

it("applies design-token colors to added and removed patch lines", () => {
  const editor = readFileSync("src/components/code/editor-pane.tsx", "utf8");
  const styles = readFileSync("src/styles.css", "utf8");
  expect(editor).toContain('inlineClassName: "kollab-diff-added"');
  expect(editor).toContain('inlineClassName: "kollab-diff-removed"');
  expect(styles).toContain(".monaco-editor .kollab-diff-added { color: var(--highlight) !important; }");
  expect(styles).toContain(".monaco-editor .kollab-diff-removed { color: var(--destructive) !important; }");
});

it("opens virtual commit patches as diff with wrapping on", () => {
  const editor = readFileSync("src/components/code/editor-pane.tsx", "utf8");
  expect(editor).toContain(String.raw`"diff": "diff"`);
  expect(editor).toContain(String.raw`file.virtual && language === "diff" ? "on" : editorConfig.wordWrap`);
});

it("labels patch tabs as Diff in the status bar", () => {
  const bar = readFileSync("src/components/code/status-bar.tsx", "utf8");
  expect(bar).toContain(`diff: "Diff"`);
});

it("hides whitespace markers in commit patches", () => {
  const editor = readFileSync("src/components/code/editor-pane.tsx", "utf8");
  expect(editor).toContain(String.raw`renderWhitespace: isPatch ? "none" : editorConfig.renderWhitespace`);
});
