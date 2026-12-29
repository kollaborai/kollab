import { expect, it } from "vitest";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { checkBundle } from "../scripts/no-loadout-bundle-2349.mjs";

it.each([
  ["append expression", 'const prefix = "Saved load"; const suffix = "out"; document.body.append(prefix + suffix);'],
  ["combined text fragments", 'const prefix = "Saved load"; const suffix = "out"; document.body.append(prefix, suffix);'],
  ["spread bound text fragments", 'const prefix = "Saved load"; const suffix = "out"; document.body.append(...[prefix, suffix]);'],
  ["runtime gap across text fragments", 'document.body.append("Saved l", window.value, "out");'],
  ["insertAdjacentText", 'const suffix = "oadout"; document.body.insertAdjacentText("beforeend", `Saved l${suffix}`);'],
  ["aria-label expression", 'const prefix = "load"; const suffix = "out"; button.setAttribute("aria-label", prefix + suffix);'],
  ["createTextNode expression", 'const prefix = "Saved load"; const suffix = "out"; document.body.appendChild(document.createTextNode(prefix + suffix));'],
])("rejects loadout wording passed to DOM %s", (_name, source) => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "kollab-2349-dom-sink-"));
  try {
    writeFileSync(path.join(directory, "app.js"), source);
    expect(() => checkBundle(directory)).toThrow(/loadout/i);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});
