import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects wording a runtime value can complete inside a template", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-dynamic-template-"));
  try {
    writeFileSync(path.join(directory, "app.js"), 'document.body.textContent = `Saved load${suffix}`;');
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
