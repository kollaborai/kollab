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
function htmlVisibleTexts(source) {
  const document = new JSDOM(source).window.document;
  document.querySelectorAll("script, style, noscript").forEach((element) => element.remove());
  const attributes = Array.from(document.querySelectorAll("*"))
    .flatMap((element) => Array.from(element.attributes, ({ name, value }) => `${name}=${value}`));
  return [document.body?.textContent ?? "", ...attributes];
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

function decodeCssEscapes(text) {
  return text.replace(
    /\\(?:([\da-f]{1,6})(?:\r\n|[\t\n\r\f ])?|([\r\n\f])|([^\n\r\f]))/gi,
    (_escape, hex, newline, character) => {
      if (hex) {
        const codePoint = Number.parseInt(hex, 16);
        return String.fromCodePoint(codePoint === 0 || codePoint > 0x10ffff ? 0xfffd : codePoint);
      }
      return newline ? "" : character;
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
        const visibleText = htmlVisibleTexts(source).find(hasVisibleLoadoutText);
        if (visibleText) {
          hits.push(`${path.relative(directory, file)}: ${visibleText.trim()}`);
        }
      }
      const scanSource = /\.css$/i.test(entry.name) ? decodeCssEscapes(source) : source;
      const literals = [...scanSource.matchAll(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`/gs)];
      const values = literals.map((literal) => decodeJavaScriptEscapes(literal[0].slice(1, -1)));
      for (let index = 0; index < literals.length; index += 1) {
        const literal = literals[index];
        const text = values[index];
        const isComparedValue = /^loadouts?$/i.test(text)
          && /(?:===|!==|==|!=)\s*$/.test(scanSource.slice(0, literal.index));
        if (hasVisibleLoadoutText(text) && !isComparedValue) {
          const term = /loadouts?/i.exec(text);
          const index = term?.index ?? -1;
          const excerpt = text.length > 200 ? `${text.slice(Math.max(0, index - 80), index + 120)}…` : text;
          hits.push(`${path.relative(directory, file)}: ${excerpt}`);
        }

        let combined = text;
        let last = index;
        while (last + 1 < literals.length) {
          const gap = scanSource.slice(
            literals[last].index + literals[last][0].length,
            literals[last + 1].index,
          );
          if (!/^\s*(?:\+\s*|,\s*)$/.test(gap)) break;
          last += 1;
          combined += values[last];
          const compared = /^loadouts?$/i.test(combined)
            && /(?:===|!==|==|!=)\s*$/.test(scanSource.slice(0, literal.index));
          if (hasVisibleLoadoutText(combined) && !compared) {
            hits.push(`${path.relative(directory, file)}: ${combined}`);
          }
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
