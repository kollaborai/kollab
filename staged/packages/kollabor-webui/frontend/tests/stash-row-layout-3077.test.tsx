import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("keeps the message flexible and the actions visible in a narrow row", () => {
  const source = readFileSync("src/components/code/git/stash-selector.tsx", "utf8");
  const row = source.slice(source.indexOf("function StashRow("), source.indexOf("// ── create stash dialog"));
  expect(row).toContain('className="min-w-0 flex-1"');
  expect(row).toContain('className="line-clamp-2 break-words text-[11px] text-foreground/80"');
  expect(row).not.toContain("group-hover:opacity-100");
  expect(row).not.toContain("w-24 shrink-0");
});

it("draws stash actions readable at rest with a touch-size target", () => {
  const source = readFileSync("src/components/code/git/stash-selector.tsx", "utf8");
  const row = source.slice(source.indexOf("function StashRow("), source.indexOf("// ── create stash dialog"));
  expect(row).not.toContain("text-foreground/25");
  expect(row.match(/text-foreground\/60/g)?.length).toBe(2);
  expect(row.match(/pointer-coarse:size-11/g)?.length).toBe(2);
});
