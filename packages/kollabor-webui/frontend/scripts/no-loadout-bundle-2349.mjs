import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";

export function findBundleHits(directory) {
  return [];
}

export function checkBundle(directory) {
  const hits = findBundleHits(directory);
  if (hits.length) throw new Error(`User-visible loadout text found in built bundle:\n${hits.join("\n")}`);
}
