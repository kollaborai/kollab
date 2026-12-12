import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

function hasVisibleLoadoutText(text) {
  for (const term of text.matchAll(/loadouts?/gi)) {
    const index = term.index ?? 0;
    if (/^Loadouts?$/i.test(text)
      || /\s/.test(text[index - 1] ?? "")
      || /\s/.test(text[index + term[0].length] ?? "")) return true;
  }
  return false;
}

// One pass over the markup that keeps only text runs: a comment, a script or style
// block, or a tag (a stray "<" included) is consumed whole and dropped, so no
// markup is left half-removed for a later step to miss.
function htmlText(source) {
  const token = /<!--[^]*?(?:-->|$)|<(script|style)\b[^>]*>[^]*?(?:<\/\1\s*>|$)|<[^>]*>?|[^<]+/gi;
  let text = "";
  for (const [part] of source.matchAll(token)) {
    if (!part.startsWith("<")) text += part;
  }
  return text.replace(/&(?:nbsp|tab|newline);|&#(?:x([\da-f]+)|(\d+));/gi, (entity, hex, decimal) => {
    const namedEntity = entity.toLowerCase();
    if (namedEntity === "&nbsp;") return " ";
    if (namedEntity === "&tab;") return "\t";
    if (namedEntity === "&newline;") return "\n";
    const codePoint = Number.parseInt(hex ?? decimal, hex ? 16 : 10);
    return Number.isInteger(codePoint) && codePoint <= 0x10ffff
      ? String.fromCodePoint(codePoint)
      : "\ufffd";
  });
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
