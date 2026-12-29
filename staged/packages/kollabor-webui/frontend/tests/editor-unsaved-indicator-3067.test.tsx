import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("uses a motion-safe warning marker aligned with the markdown toggle", () => {
  const source = readFileSync("src/components/code/editor-pane.tsx", "utf8");
  const toggle = source.match(/className="([^"]+)"\s*>\s*\{mdPreview \?/s)?.[1] ?? "";
  const marker = source.match(/<span className="([^"]+)"\s*\/>\s*unsaved/)?.[1] ?? "";
  const status = source.match(/<div className=\{`([^`]+)`\}>\s*<span className="[^"]+"\s*\/>\s*unsaved/)?.[1] ?? "";
  expect(marker).toContain("bg-amber-500");
  expect(marker).toContain("motion-safe:animate-pulse");
  expect(toggle).toContain("h-6");
  expect(status).toContain("h-6");
  expect(status).toContain("items-center");
});

it("calls a dirty file unsaved in the status bar too", () => {
  const source = readFileSync("src/components/code/status-bar.tsx", "utf8");
  expect(source).not.toMatch(/>\s*modified\s*</);
  expect(source).toMatch(/>\s*unsaved\s*</);
});

it("keeps the status bar on one row in a narrow editor, unsaved and language stay", () => {
  const bar = readFileSync("src/components/code/status-bar.tsx", "utf8");
  expect(bar).toContain("@container");
  expect(bar).toContain("whitespace-nowrap");
  expect(bar.match(/@max-sm:hidden/g)?.length).toBe(4);
  expect(bar).toContain("motion-safe:animate-pulse");
  expect(bar).not.toMatch(/[" ]animate-pulse/);
});
