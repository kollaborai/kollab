import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { asyncWaitForFunctionLines } from "./wait-for-function-guard.mjs";

const testsDir = path.dirname(fileURLToPath(import.meta.url));

function testFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : testFiles(full);
    return /\.(mjs|js|ts|tsx)$/.test(entry.name) ? [full] : [];
  });
}

describe("waitForFunction predicates (#2893)", () => {
  it("never hands Playwright an async predicate", () => {
    const offenders = testFiles(testsDir).flatMap((file) =>
      asyncWaitForFunctionLines(readFileSync(file, "utf8"), file).map(
        (line) => `${path.relative(testsDir, file)}:${line}`,
      ),
    );
    expect(offenders).toEqual([]);
  }, 30_000); // parses every browser test that calls waitForFunction; seconds under a loaded full run
});
