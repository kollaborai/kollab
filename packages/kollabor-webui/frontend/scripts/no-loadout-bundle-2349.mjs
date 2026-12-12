import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export function findBundleHits(directory) {
  const hits = [];
  const visit = (current) => {
    for (const entry of readdirSync(current, { withFileTypes: true })) {
      const file = path.join(current, entry.name);
      if (entry.isDirectory()) {
        visit(file);
        continue;
      }
      if (!/\.(?:html?|css|js)$/i.test(entry.name)) continue;
      if (/^_virtual_kollab-changelog-/i.test(entry.name)) continue;
      const source = readFileSync(file, "utf8");
      const literals = source.matchAll(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`/gs);
      for (const literal of literals) {
        const text = literal[0].slice(1, -1);
        const term = /loadouts?/i.exec(text);
        const index = term?.index ?? -1;
        const visible = term !== null && (
          /^(?:Loadout|Loadouts)$/i.test(text)
          || /\s/.test(text[index - 1] ?? "")
          || /\s/.test(text[index + term[0].length] ?? "")
        );
        if (visible) {
          const excerpt = text.length > 200 ? `${text.slice(Math.max(0, index - 80), index + 120)}…` : text;
          hits.push(`${path.relative(directory, file)}: ${excerpt}`);
        }
      }
    }
  };
  visit(directory);
  return hits;
}

export function checkBundle(directory) {
  const hits = findBundleHits(directory);
  if (hits.length) throw new Error(`User-visible loadout text found in built bundle:\n${hits.join("\n")}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const directory = process.argv[2];
  if (!directory) throw new Error("Usage: node scripts/no-loadout-bundle-2349.mjs <built-bundle-directory>");
  checkBundle(directory);
}
