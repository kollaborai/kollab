import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects loadout text assembled at runtime and assigned to Text.data", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-text-data-sink-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const suffix = getSuffix(); const label = ["l", suffix, "out"].join(""); '
        + 'const node = document.createTextNode(""); node.data = label; document.body.append(node);',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
