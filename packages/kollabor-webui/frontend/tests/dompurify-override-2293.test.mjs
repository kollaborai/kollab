import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

const frontendRoot = new URL("../", import.meta.url);

async function readJson(file) {
  return JSON.parse(await readFile(new URL(file, frontendRoot), "utf8"));
}

test("DOMPurify override and Monaco lock entry stay outside the vulnerable range", async () => {
  const [manifest, lockfile] = await Promise.all([
    readJson("package.json"),
    readJson("package-lock.json"),
  ]);
  const override = manifest.overrides.dompurify;
  const lockedDomPurify = lockfile.packages["node_modules/dompurify"].version;
  const monacoDomPurify = lockfile.packages["node_modules/monaco-editor"].dependencies.dompurify;

  assert.equal(override, "3.5.1");
  assert.equal(lockedDomPurify, override);
  assert.equal(monacoDomPurify, override);
});
