import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const packageJson = JSON.parse(readFileSync("package.json", "utf8")) as {
  overrides: { dompurify: string };
};
const packageLock = JSON.parse(readFileSync("package-lock.json", "utf8")) as {
  packages: Record<string, { version?: string }>;
};

test("Monaco resolves a DOMPurify version outside the vulnerable range", () => {
  const override = packageJson.overrides.dompurify;
  const lockedVersion = packageLock.packages["node_modules/dompurify"]?.version;

  assert.ok(override, "DOMPurify must remain overridden");
  assert.equal(lockedVersion, override, "the lockfile must match the override");
  assert.ok(
    compareVersions(lockedVersion, "3.5.0") >= 0,
    `DOMPurify ${lockedVersion} is affected by the frontend audit advisory`,
  );
});

function compareVersions(left: string | undefined, right: string): number {
  assert.ok(left, "DOMPurify must be present in the lockfile");
  const leftParts = left.split(".").map(Number);
  const rightParts = right.split(".").map(Number);

  for (let index = 0; index < rightParts.length; index += 1) {
    const difference = (leftParts[index] ?? 0) - (rightParts[index] ?? 0);
    if (difference !== 0) return difference;
  }

  return 0;
}
