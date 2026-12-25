import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

function checkSource(source: string) {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-multi-value-"));
  try {
    writeFileSync(path.join(directory, "app.js"), source);
    checkBundle(directory);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

it("rejects wording spelled across fixed text between two runtime values", () => {
  expect(() => checkSource("document.body.textContent = `Saved ${window.a}oad${window.b}`;")).toThrow(
    /Saved \$\{\.\.\.\}oad\$\{\.\.\.\}/,
  );
});

it("rejects wording spelled by an array joined with an empty separator", () => {
  expect(() => checkSource('document.body.textContent = ["Saved l", window.value, "ut"].join("");')).toThrow(
    /l\$\{\.\.\.\}ut/,
  );
});

it("allows runtime values around ordinary words", () => {
  expect(() => checkSource("document.body.textContent = `Saved ${window.a} of ${window.b} profiles`;")).not.toThrow();
  expect(() => checkSource('document.body.textContent = ["Saved ", window.value, " profiles"].join("");')).not.toThrow();
});
