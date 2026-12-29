import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const proofSource = await readFile(new URL("./slash-command-catalog-browser-acceptance.mjs", import.meta.url), "utf8");

test("slash command browser proof builds without a worktree dist directory", () => {
  assert.equal(proofSource.includes("Built frontend is missing"), false,
    "the proof must not require a separately built frontend");
  assert.equal(/path\.join\(frontendRoot,\s*"dist",\s*"index\.html"\)/.test(proofSource), false,
    "the proof must not read build output from the source worktree");
  assert.equal(/\bawait build\(/.test(proofSource), true, "the proof must build its own frontend");
  assert.equal(proofSource.includes("mkdtempSync"), true, "the proof must use temporary output");
  assert.equal(/outDir\s*:/.test(proofSource), true, "the proof must direct Vite to temporary output");
});
