import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects forbidden wording assembled through values assigned to a visible sink", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-visible-sink-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const prefix = "Saved load"; const suffix = "out"; document.body.textContent = prefix + suffix;',
    );
    expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
