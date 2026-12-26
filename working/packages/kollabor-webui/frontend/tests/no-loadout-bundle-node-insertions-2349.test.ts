import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it.each([
  ["insertBefore", 'parent.insertBefore(new Text(prefix + suffix), anchor);'],
  ["replaceChild", 'parent.replaceChild(new Text(prefix + suffix), oldNode);'],
  ["replaceWith", 'oldNode.replaceWith(new Text(prefix + suffix));'],
])("rejects loadout text inserted through %s", (_name, insertion) => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-node-insertion-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      `const prefix = "Saved load"; const suffix = "out"; ${insertion}`,
    );
    expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
