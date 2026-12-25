import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it.each([
  ["insertAdjacentHTML", 'const prefix = "Saved load"; const suffix = "out"; document.body.insertAdjacentHTML("beforeend", "<span>" + prefix + suffix + "</span>");'],
  ["outerHTML", 'const prefix = "Saved load"; const suffix = "out"; document.body.outerHTML = "<span>" + prefix + suffix + "</span>";'],
])("rejects rendered wording through %s", (_name, source) => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-sink-"));
  try {
    writeFileSync(path.join(directory, "app.js"), source);
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
