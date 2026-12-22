import { afterEach, expect, it } from "vitest";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

const temporaryDirectories: string[] = [];
afterEach(() => {
  for (const directory of temporaryDirectories.splice(0)) {
    rmSync(directory, { recursive: true, force: true });
  }
});

function bundleDirectory(): string {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-"));
  temporaryDirectories.push(directory);
  return directory;
}

it("rejects user-visible loadout text in built JavaScript", () => {
  const directory = bundleDirectory();
  mkdirSync(path.join(directory, "assets"));
  writeFileSync(path.join(directory, "assets", "app.js"), 'const label="Saved loadouts";');
  expect(() => checkBundle(directory)).toThrow(/Saved loadouts/);
});

it("allows internal names in built JavaScript", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), 'const path="/loadouts"; const type="LoadoutManager";');
  expect(() => checkBundle(directory)).not.toThrow();
});

it("allows a lowercase API value but rejects a bare Loadout label", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), "const shared=scope===\"loadout\";const s=source===\"loadouts\";");
  expect(() => checkBundle(directory)).not.toThrow();
  writeFileSync(path.join(directory, "label.js"), "const title=\"Loadout\";");
  expect(() => checkBundle(directory)).toThrow(/label\.js: Loadout/);
});

it("rejects a standalone lowercase loadout label in built JavaScript", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), 'document.body.textContent="loadout";');
  expect(() => checkBundle(directory)).toThrow(/app\.js: loadout/);
});

it("finds visible copy after an internal name in the same bundle literal", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), 'const label="loadout_key Saved loadout";');
  expect(() => checkBundle(directory)).toThrow(/Saved loadout/);
});

it("decodes escaped whitespace before checking built JavaScript copy", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), String.raw`const label="Saved\x20loadouts";`);
  expect(() => checkBundle(directory)).toThrow(/Saved.*loadouts/);
});

it("rejects visible wording assembled from adjacent JavaScript literals", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), 'document.title="Saved Load"+"out";');
  expect(() => checkBundle(directory)).toThrow(/Saved Loadout/);
});

it("rejects visible wording assembled from array string fragments", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.js"), 'document.body.textContent=["Saved load","out"].join("");');
  expect(() => checkBundle(directory)).toThrow(/Saved loadout/);
});

it("decodes CSS escapes in generated visible content", () => {
  const directory = bundleDirectory();
  writeFileSync(path.join(directory, "app.css"), String.raw`.label::after{content:"Saved \6c oadout"}`);
  expect(() => checkBundle(directory)).toThrow(/Saved loadout/);
});
