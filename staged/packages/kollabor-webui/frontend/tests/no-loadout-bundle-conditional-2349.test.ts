import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it("rejects wording assembled through a conditional template binding", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-conditional-template-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const suffix = window.flag ? "out" : "x"; document.body.textContent = `Saved ${"load" + suffix}`;',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

it("rejects conditional wording returned from a called template binding", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-conditional-call-"));
  try {
    writeFileSync(
      path.join(directory, "app.js"),
      'const suffix = () => window.flag ? "out" : "x"; document.body.textContent = `Saved ${"load" + suffix()}`;',
    );
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
