import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const testsDir = path.dirname(fileURLToPath(import.meta.url));

// Playwright calls a waitForFunction predicate without awaiting it. An async
// predicate (or one that returns a Promise) is truthy at once, so the wait
// checks nothing. Poll async page checks with until() and page.evaluate().
const ASYNC_PREDICATE = /waitForFunction\(\s*(?:async\b|(?:\([^()]*\)|[\w$]+)\s*=>\s*new Promise\b)/g;

function testFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : testFiles(full);
    return /\.(mjs|js|ts|tsx)$/.test(entry.name) ? [full] : [];
  });
}

describe("waitForFunction predicates (#2893)", () => {
  it("never hands Playwright an async predicate", () => {
    const offenders = testFiles(testsDir).flatMap((file) => {
      const text = readFileSync(file, "utf8");
      return [...text.matchAll(ASYNC_PREDICATE)].map(
        (match) => `${path.relative(testsDir, file)}:${text.slice(0, match.index).split("\n").length}`,
      );
    });
    expect(offenders).toEqual([]);
  });
});
