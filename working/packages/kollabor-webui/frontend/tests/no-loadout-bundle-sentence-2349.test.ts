import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

function check(text: string) {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-sentence-"));
  try {
    writeFileSync(path.join(directory, "app.js"), `document.body.textContent=${JSON.stringify(text)};`);
    checkBundle(directory);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

it.each([
  ["a comma after the word", "Loadout, saved"],
  ["a period ending a sentence", "Save loadout."],
  ["a question mark ending a sentence", "Delete this loadout?"],
])("rejects visible loadout text with %s", (_name, text) => {
  expect(() => check(text)).toThrow(/loadout/i);
});

it.each([
  ["a file name", "loadouts.json"],
  ["an api path", "/api/loadouts"],
  ["an internal id", "loadout_id"],
  ["clean text", "Saved provider"],
])("accepts %s", (_name, text) => {
  expect(() => check(text)).not.toThrow();
});
