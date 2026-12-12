import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";

function hasVisibleLoadoutText(text) {
  for (const term of text.matchAll(/loadouts?/gi)) {
    const index = term.index ?? 0;
    if (/^Loadouts?$/i.test(text)
      || /\s/.test(text[index - 1] ?? "")
      || /\s/.test(text[index + term[0].length] ?? "")) return true;
  }
  return false;
}

// Let the HTML parser decode the full named and numeric character-reference sets.
function htmlText(source) {
  const document = new JSDOM(source).window.document;
  document.querySelectorAll("script, style, noscript").forEach((element) => element.remove());
  return document.body?.textContent ?? "";
}

function decodeJavaScriptEscapes(text) {
  return text.replace(
    /\\(?:x([\da-f]{2})|u([\da-f]{4})|u\{([\da-f]+)\}|([\\'"`nrtfv]))/gi,
    (_escape, hex, unicode, codePoint, character) => {
      if (hex) return String.fromCharCode(Number.parseInt(hex, 16));
      if (unicode) return String.fromCharCode(Number.parseInt(unicode, 16));
      if (codePoint) return String.fromCodePoint(Number.parseInt(codePoint, 16));
      return ({ n: "\n", r: "\r", t: "\t", f: "\f", v: "\v" })[character] ?? character;
    },
  );
}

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
      if (/\.html?$/i.test(entry.name)) {
        const visibleText = htmlText(source);
        if (hasVisibleLoadoutText(visibleText)) {
          hits.push(`${path.relative(directory, file)}: ${visibleText.trim()}`);
        }
      }
      const literals = source.matchAll(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`/gs);
      for (const literal of literals) {
        const text = decodeJavaScriptEscapes(literal[0].slice(1, -1));
        const isComparedValue = /^loadouts?$/i.test(text)
          && /(?:===|!==|==|!=)\s*$/.test(source.slice(0, literal.index));
        if (hasVisibleLoadoutText(text) && !isComparedValue) {
          const term = /loadouts?/i.exec(text);
          const index = term?.index ?? -1;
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
