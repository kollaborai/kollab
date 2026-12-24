import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("decodes named HTML spacing entities before checking visible copy", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-space-"));
  try {
    writeFileSync(path.join(directory, "index.html"), "<main>Saved&ensp;Loadout</main>");
    expect(() => checkBundle(directory)).toThrow(/Saved.*Loadout/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}, 30_000);
