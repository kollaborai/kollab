// Clean-room review round 4, on 0db418653.
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

const source = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components/shell/AppSidebar.tsx"),
  "utf8",
);

// A character moves only when its avatar is told it is the active view; the active sidebar row must say so.
it("every sidebar avatar that can be the active row asks to animate", () => {
  const avatars = [...source.matchAll(/<MascotAvatar\b[\s\S]*?\/>/g)].map((match) => ({
    line: source.slice(0, match.index).split("\n").length,
    tag: match[0],
  }));
  const active = avatars.filter(({ tag }) => /activity=\{[^}]*activeId/.test(tag));
  expect(active.length).toBeGreaterThanOrEqual(2);
  expect(active.filter(({ tag }) => !/animationPriority=/.test(tag)).map(({ line }) => `AppSidebar.tsx:${line}`)).toEqual([]);
});
