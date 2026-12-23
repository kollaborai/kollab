import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects user-visible loadout text in raw HTML bundle content", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-"));
  try {
    writeFileSync(path.join(directory, "index.html"), "<main>Saved loadouts</main>");
    expect(() => checkBundle(directory)).toThrow(/Saved loadouts/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}, 30_000);

it("decodes numeric character references before checking HTML copy", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-entity-"));
  try {
    writeFileSync(path.join(directory, "index.html"), "<main>Saved load&#111;uts</main>");
    expect(() => checkBundle(directory)).toThrow(/Saved loadouts/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

it("decodes character references in visible HTML attributes", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-attribute-"));
  try {
    writeFileSync(path.join(directory, "index.html"), '<button title="Saved&#32;Loadout">Settings</button>');
    expect(() => checkBundle(directory)).toThrow(/Saved Loadout/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}, 30_000);

it("decodes named whitespace references before checking HTML copy", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-html-named-entity-"));
  try {
    writeFileSync(path.join(directory, "index.html"), "<main>Saved&Tab;Loadout</main>");
    expect(() => checkBundle(directory)).toThrow(/Saved.*Loadout/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
