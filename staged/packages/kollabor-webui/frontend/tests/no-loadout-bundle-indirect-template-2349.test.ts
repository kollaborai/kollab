import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects unresolved template wording when a variable is later rendered", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-indirect-template-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const label = `l${window.value}t`; document.body.append(label);',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
