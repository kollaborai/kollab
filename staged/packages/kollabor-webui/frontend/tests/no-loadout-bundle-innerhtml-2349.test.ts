import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects loadout wording assembled from bound values in innerHTML", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-innerhtml-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const prefix = "Saved load"; const suffix = "out"; document.body.innerHTML = "<span>" + prefix + suffix + "</span>";',
    );
    expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
