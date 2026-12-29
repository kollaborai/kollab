import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it.each([
  'const suffix = window.value; document.body.textContent = `lo${suffix}`;',
  'const prefix = window.value; document.body.textContent = `${prefix}out`;',
  'document.body.textContent = `${window.prefix}o${window.suffix}`;',
])("rejects visible wording that unresolved template expressions can complete", (source) => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-dynamic-gaps-"));
  try {
    writeFileSync(path.join(directory, "app.js"), source);
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
