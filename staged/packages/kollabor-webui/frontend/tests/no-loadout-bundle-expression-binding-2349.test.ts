import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects wording concatenated from separately declared runtime values", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-expression-binding-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const prefix = "load"; const suffix = "out"; document.body.textContent = `Saved ${prefix + suffix}`;',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
