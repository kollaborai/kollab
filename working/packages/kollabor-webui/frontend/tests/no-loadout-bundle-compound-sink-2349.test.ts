import { afterEach, expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

const temporaryDirectories: string[] = [];
afterEach(() => {
  for (const directory of temporaryDirectories.splice(0)) {
    rmSync(directory, { recursive: true, force: true });
  }
});

it("rejects visible wording completed by a runtime value in a compound text sink", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-"));
  temporaryDirectories.push(directory);
  writeFileSync(
    path.join(directory, "app.js"),
    'const suffix=location.hash.slice(1); element.textContent += "Saved lo" + suffix + "out";',
  );

  expect(() => checkBundle(directory)).toThrow(/Saved loadout/i);
});
