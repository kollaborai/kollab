import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects visible loadout wording next to punctuation", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-punctuation-"));
  try {
    writeFileSync(path.join(directory, "app.js"), 'document.body.textContent="loadout!";');
    expect(() => checkBundle(directory)).toThrow(/loadout!/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

it("rejects visible wording assembled inside a template interpolation", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-template-"));
  try {
    writeFileSync(path.join(directory, "app.js"), 'document.body.textContent = `Saved load${"out"}`;');
    expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
