import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects visible wording joined by String.concat", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-concat-"));
  try {
    writeFileSync(path.join(directory, "app.js"), 'document.body.textContent = "Saved load".concat("out");');
    expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
