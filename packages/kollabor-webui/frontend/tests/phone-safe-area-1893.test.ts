// viewport-fit=cover makes iOS draw the page under the status bar, so every surface that reaches
// the top of the screen has to start below it (#1893). `safe-top` is that inset; a centered dialog
// is capped so it cannot grow into the bar.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8");

test("the pages iOS draws under the status bar get the inset from the stylesheet", () => {
  for (const page of ["index.html", "src/phonelink/loader/index.html"]) expect(read(page)).toContain("viewport-fit=cover");
  const css = read("src/styles.css");

  expect(css).toMatch(/--safe-top:\s*env\(safe-area-inset-top, 0px\)/);
  expect(css).toMatch(/\.safe-top\s*\{\s*border-top:\s*var\(--safe-top\) solid transparent/);
});

test.each([
  ["the app shell", "src/App.tsx", /<SidebarProvider className=\{`safe-top /],
  ["the chat pane's height", "src/App.tsx", /h-\[calc\(var\(--visual-viewport-height,100svh\)-1rem-var\(--safe-top\)\)\]/],
  ["a right sheet", "src/components/ui/sheet.tsx", /side === "right" &&\s*"safe-top /],
  ["a left sheet", "src/components/ui/sheet.tsx", /side === "left" &&\s*"safe-top /],
  ["a centered dialog", "src/components/ui/dialog.tsx", /"fixed top-\[50%\][^"]* max-h-\[calc\(100dvh-2\*var\(--safe-top\)\)\] /],
  ["the full-screen product preview", "src/components/learn/LearnPage.tsx", /className="safe-top [^"]*inset-0 top-0 /],
  ["the image viewer", "src/components/media/media-view.tsx", /className="safe-top safe-left safe-right fixed inset-0 /],
])("%s starts below the iPhone status bar", (_surface, file, pattern) => {
  expect(read(file)).toMatch(pattern);
});

test("the plugin dialog does not lift the cap that keeps dialogs clear of the status bar", () => {
  expect(read("src/plugins/install.tsx")).not.toMatch(/max-h-\[100dvh\]/);
});
