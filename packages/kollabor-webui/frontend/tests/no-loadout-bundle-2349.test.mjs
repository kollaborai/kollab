import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

test("rejects user-visible loadout text in built JavaScript", (t) => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-"));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  mkdirSync(path.join(directory, "assets"));
  writeFileSync(path.join(directory, "assets", "app.js"), 'const label="Saved loadouts";');
  assert.throws(() => checkBundle(directory), /Saved loadouts/);
});
