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

function bundleWith(source: string): string {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-3161-"));
  temporaryDirectories.push(directory);
  writeFileSync(path.join(directory, "app.js"), source);
  return directory;
}

it("finds visible loadout text after a quote-carrying regular expression and a nested template", () => {
  const directory = bundleWith('const quote=/"/g;const nested=`outer ${`inner`} tail`;const label="Saved loadouts";');
  expect(() => checkBundle(directory)).toThrow(/Saved loadouts/);
});

it("allows an internal loadout value passed to a plain function call", () => {
  const directory = bundleWith('setSource("loadout");');
  expect(() => checkBundle(directory)).not.toThrow();
});

it("allows an internal loadout template passed to a plain function call", () => {
  const directory = bundleWith("setSource(`loadout`);");
  expect(() => checkBundle(directory)).not.toThrow();
});

it("still refuses a loadout value passed to a DOM attribute call", () => {
  const directory = bundleWith('node.setAttribute("title","loadout");');
  expect(() => checkBundle(directory)).toThrow(/loadout/);
});
