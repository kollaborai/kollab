import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects wording joined from statically declared array fragments", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-expression-array-binding-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const first = ["lo", "ad"]; const last = ["out"]; document.body.textContent = `Saved ${first.join("") + last.join("")}`;',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
