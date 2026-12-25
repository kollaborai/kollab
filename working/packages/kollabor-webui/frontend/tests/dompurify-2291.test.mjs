import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const packageJson = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
const packageLock = JSON.parse(readFileSync(new URL("../package-lock.json", import.meta.url), "utf8"));

test("the Monaco DOMPurify override resolves to the patched release", () => {
  const override = packageJson.overrides.dompurify;
  const resolved = packageLock.packages["node_modules/dompurify"].version;
  assert.equal(resolved, override);
  assert.ok(
    resolved.localeCompare("3.5.0", undefined, { numeric: true }) >= 0,
    `DOMPurify ${resolved} is in the vulnerable range below 3.5.0`,
  );
});
