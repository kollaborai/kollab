export type TaggedTextPart = { type: "text"; text: string } | { type: "tag"; name: string; content: string };

type Open = { name: string; close: number };
type Mask = { start: number; end: number };
type BacktickRun = { start: number; end: number; length: number };

const TAG = /<(\/?)([a-z][\w-]*)>/gi;
const CONTAINER = /(?: {0,3}(?:>[ \t]?|(?:[-*+]|\d{1,9}[.)])[ \t]+))*/y;
const FENCE_OPEN = / {0,3}(`{3,}|~{3,})/y;
const FENCE_CLOSE = /^((?: {0,3}>)*) {0,3}(`{3,}|~{3,})\s*$/;
const ATX_HEADING = / {0,3}#{1,6}(?:[ \t]|\r?\n|$)/y;
const THEMATIC_BREAK = / {0,3}(?:\*(?:[ \t]*\*){2,}|-(?:[ \t]*-){2,}|_(?:[ \t]*_){2,})[ \t]*\r?(?:\n|$)/y;
const SETEXT_HEADING = / {0,3}(?:=+|-+)[ \t]*\r?(?:\n|$)/y;
const BLOCKQUOTE_PREFIX = /^(?: {0,3}>[ \t]?)+/;
const BLANK_LINE = /\n(?:[ \t]*>)*[ \t\r]*\n/g;
const INDENTED = /(?: {4}| {0,3}\t)/y;
const LIST_CONTINUATION_SCAN_LIMIT = 128;

/** Split only registered, complete tags. Tag content is returned raw; code spans, fences, indented blocks and escaped `<` stay text. */
export function splitPluginTags(text: string, names: readonly string[]): TaggedTextPart[] {
  const allowed = new Set(names.filter((name) => /^[a-z][\w-]*$/i.test(name)));
  if (allowed.size === 0) return [{ type: "text", text }];
  const openers = new RegExp(`<(${[...allowed].join("|")})>`);
  if (!openers.test(text)) {
    return [{ type: "text", text }];
  }
  const canSkipMarkdownMasking = text.startsWith("<")
    && !text.includes("\n")
    && !text.includes("\r")
    && !text.includes("`")
    && !text.includes("\\");
  const masked = canSkipMarkdownMasking ? [] : maskedRanges(text);
  let maskedCursor = 0;
  let hasUnmaskedOpener = false;
  for (const range of masked) {
    if (openers.test(text.slice(maskedCursor, range.start))) {
      hasUnmaskedOpener = true;
      break;
    }
    maskedCursor = range.end;
  }
  if (!hasUnmaskedOpener) hasUnmaskedOpener = openers.test(text.slice(maskedCursor));
  if (!hasUnmaskedOpener) return [{ type: "text", text }];

  const opens = pairTags(text, allowed, masked);
  const parts: TaggedTextPart[] = [];
  let cursor = 0;
  for (const [index, open] of opens) {
    if (open.close < 0 || index < cursor) continue;
    if (cursor < index) parts.push({ type: "text", text: text.slice(cursor, index) });
    parts.push({ type: "tag", name: open.name, content: text.slice(index + open.name.length + 2, open.close) });
    cursor = open.close + open.name.length + 3;
  }
  if (cursor < text.length || !parts.length) parts.push({ type: "text", text: text.slice(cursor) });
  return parts;
}

/** Pair open tags with closes in one pass: a close takes the nearest pending open of its name. Tags inside a masked range are ignored. */
function pairTags(text: string, allowed: ReadonlySet<string>, masked: readonly Mask[]): [number, Open][] {
  if (masked.length === 0 && allowed.size === 1) {
    const name = allowed.values().next().value;
    if (name) {
      const openingTag = `<${name}>`;
      const closingTag = `</${name}>`;
      const closingIndex = text.indexOf(closingTag);
      if (closingIndex !== -1 && text.indexOf(closingTag, closingIndex + closingTag.length) === -1) {
        const openingIndex = text.lastIndexOf(openingTag, closingIndex);
        return openingIndex === -1 ? [] : [[openingIndex, { name, close: closingIndex }]];
      }
      const pending: number[] = [];
      const opens: [number, Open][] = [];
      let cursor = 0;
      while (cursor < text.length) {
        const openingIndex = text.indexOf(openingTag, cursor);
        const closingIndex = text.indexOf(closingTag, cursor);
        if (closingIndex !== -1 && (openingIndex === -1 || closingIndex < openingIndex)) {
          const openIndex = pending.pop();
          if (openIndex !== undefined) opens.push([openIndex, { name, close: closingIndex }]);
          cursor = closingIndex + closingTag.length;
        } else if (openingIndex !== -1) {
          pending.push(openingIndex);
          cursor = openingIndex + openingTag.length;
        } else {
          break;
        }
      }
      return opens.sort(([left], [right]) => left - right);
    }
  }

  const opens: [number, Open][] = [];
  const pending = new Map<string, number[]>();
  let mask = 0;
  for (const match of text.matchAll(TAG)) {
    const [, slash, name] = match;
    const index = match.index ?? 0;
    if (!name || !allowed.has(name)) continue;
    while (mask < masked.length && masked[mask].end <= index) mask++;
    if (mask < masked.length && masked[mask].start <= index) continue;
    if (slash) {
      const openIndex = pending.get(name)?.pop();
      if (openIndex !== undefined) opens.push([openIndex, { name, close: index }]);
      continue;
    }
    const stack = pending.get(name);
    if (stack) stack.push(index);
    else pending.set(name, [index]);
  }
  return opens.sort(([left], [right]) => left - right);
}

/** Ranges no tag may open or close in: code blocks, code spans and backslash escapes, in text order. */
function maskedRanges(text: string): Mask[] {
  const masked: Mask[] = [];
  const codeSpanClosers = indexCodeSpanClosers(text);
  let index = 0;
  let previousIndentedCode = false;
  while (index < text.length) {
    if (index === 0 || text[index - 1] === "\n") {
      if (isBlankLineAt(text, index)) {
        index = lineEnd(text, index);
        continue;
      }
      const indentedCode = startsIndentedCode(text, index, previousIndentedCode);
      const blockEnd = codeBlockEnd(text, index, indentedCode);
      if (blockEnd >= 0) {
        masked.push({ start: index, end: blockEnd });
        previousIndentedCode = indentedCode;
        index = blockEnd;
        continue;
      }
      previousIndentedCode = false;
    }
    if (text[index] === "\\") {
      masked.push({ start: index, end: index + 2 });
      index += 2;
      continue;
    }
    if (text[index] === "`") {
      const end = codeSpanEnd(text, index, codeSpanClosers);
      masked.push({ start: index, end });
      index = end;
      continue;
    }
    index++;
  }
  return masked;
}

/** Pair each backtick run with the next run of the same length in the same Markdown block. */
function indexCodeSpanClosers(text: string): ReadonlyMap<number, number> {
  const runs: BacktickRun[] = [];
  const blockBoundaries: number[] = [];
  const listItems: number[] = [];
  let previousIndentedCode = false;
  let paragraphQuoteDepth = 0;
  for (let index = 0; index < text.length; ) {
    if (index === 0 || text[index - 1] === "\n") {
      if (isBlankLineAt(text, index)) {
        paragraphQuoteDepth = 0;
      } else {
        const indentedCode = startsIndentedCode(text, index, previousIndentedCode);
        const blockEnd = codeBlockEnd(text, index, indentedCode);
        if (blockEnd >= 0) {
          blockBoundaries.push(index);
          paragraphQuoteDepth = 0;
          previousIndentedCode = indentedCode;
          index = blockEnd;
          continue;
        }
        previousIndentedCode = false;
        const quotePrefix = BLOCKQUOTE_PREFIX.exec(text.slice(index, lineEnd(text, index)))?.[0] ?? "";
        const currentQuoteDepth = quoteDepth(quotePrefix);
        if (startsListItem(text, index)) listItems.push(index);
        if (startsMarkdownBlock(text, index, paragraphQuoteDepth)) {
          blockBoundaries.push(index);
          paragraphQuoteDepth = currentQuoteDepth;
        } else if (currentQuoteDepth > 0) {
          paragraphQuoteDepth = currentQuoteDepth;
        }
      }
    }
    if (text[index] !== "`") {
      index++;
      continue;
    }
    const start = index;
    while (text[index] === "`") index++;
    let precedingBackslashes = 0;
    for (let cursor = start - 1; cursor >= 0 && text[cursor] === "\\"; cursor--) {
      precedingBackslashes++;
    }
    if (precedingBackslashes % 2 === 0) {
      runs.push({ start, end: index, length: index - start });
    }
  }

  const closers = new Map<number, number>();
  const pending = new Map<number, BacktickRun>();
  const blankLines = text.matchAll(BLANK_LINE);
  let blank = blankLines.next();
  let block = 0;
  let list = 0;
  for (const run of runs) {
    while (!blank.done && blank.value.index < run.start) {
      pending.clear();
      blank = blankLines.next();
    }
    while (block < blockBoundaries.length && blockBoundaries[block] <= run.start) {
      pending.clear();
      block++;
    }
    while (list < listItems.length && listItems[list] <= run.start) {
      pending.clear();
      list++;
    }
    const opener = pending.get(run.length);
    if (opener) closers.set(opener.start, run.end);
    pending.set(run.length, run);
  }
  return closers;
}

/** Block markers end the paragraph, so an unmatched inline-code opener cannot hide later tags. */
function startsMarkdownBlock(text: string, index: number, paragraphQuoteDepth: number): boolean {
  const quotePrefix = BLOCKQUOTE_PREFIX.exec(text.slice(index, lineEnd(text, index)))?.[0] ?? "";
  const currentQuoteDepth = quoteDepth(quotePrefix);
  if (currentQuoteDepth > 0) {
    if (index === 0) return true;
    const previousLineEnd = index - 1;
    const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
    const previousPrefix = BLOCKQUOTE_PREFIX.exec(text.slice(previousLineStart, previousLineEnd))?.[0] ?? "";
    if (
      quoteDepth(previousPrefix) !== currentQuoteDepth &&
      paragraphQuoteDepth !== currentQuoteDepth
    ) return true;
  }
  const contentIndex = index + quotePrefix.length;
  ATX_HEADING.lastIndex = contentIndex;
  if (ATX_HEADING.test(text)) return true;
  if (index > 0) {
    const previousLineEnd = index - 1;
    const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
    const previousPrefix = BLOCKQUOTE_PREFIX.exec(text.slice(previousLineStart, previousLineEnd))?.[0] ?? "";
    ATX_HEADING.lastIndex = previousLineStart + previousPrefix.length;
    if (ATX_HEADING.test(text)) return true;
  }
  THEMATIC_BREAK.lastIndex = contentIndex;
  if (THEMATIC_BREAK.test(text)) return true;
  SETEXT_HEADING.lastIndex = contentIndex;
  if (index > 0 && SETEXT_HEADING.test(text)) {
    const previousLineEnd = index - 1;
    const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
    const previousPrefix = BLOCKQUOTE_PREFIX.exec(text.slice(previousLineStart, previousLineEnd))?.[0] ?? "";
    if (text.slice(previousLineStart + previousPrefix.length, previousLineEnd).trim()) return true;
  }
  return false;
}

/** Index just past the code span that opens at this backtick run. The closer is a run of exactly the same length in the same paragraph; with none, the opening run is literal text. */
function codeSpanEnd(text: string, index: number, closers: ReadonlyMap<number, number>): number {
  let runEnd = index;
  while (text[runEnd] === "`") runEnd++;
  return closers.get(index) ?? runEnd;
}

/** Where the code block that starts at this line start ends, or -1 when none starts here. A fence may follow quote and list markers. */
function codeBlockEnd(
  text: string,
  index: number,
  indentedCode = startsIndentedCode(text, index, false),
): number {
  if (indentedCode) return lineEnd(text, index);
  const listIndent = listContinuationIndent(text, index);
  CONTAINER.lastIndex = index + listIndent;
  CONTAINER.exec(text);
  const prefix = text.slice(index, CONTAINER.lastIndex);
  FENCE_OPEN.lastIndex = CONTAINER.lastIndex;
  const marker = FENCE_OPEN.exec(text)?.[1];
  if (!marker) return -1;
  // A backtick fence's info string cannot hold a backtick: such a line is an inline code span, not a fence.
  if (marker[0] === "`" && text.slice(FENCE_OPEN.lastIndex, lineEnd(text, index)).includes("`")) return -1;
  return fenceEnd(text, index, marker, quoteDepth(prefix), listIndent);
}

/** Number of block quote markers in a line prefix. */
function quoteDepth(prefix: string): number {
  return prefix.split(">").length - 1;
}

/** Index just past the newline that ends the line holding `index`, or the text end. */
function lineEnd(text: string, index: number): number {
  const newline = text.indexOf("\n", index);
  return newline < 0 ? text.length : newline + 1;
}

/** Whether this physical line begins a new indented code block or continues one. */
function startsIndentedCode(text: string, index: number, previousIndentedCode: boolean): boolean {
  const quotePrefix = BLOCKQUOTE_PREFIX.exec(text.slice(index, lineEnd(text, index)))?.[0] ?? "";
  const contentIndex = index + quotePrefix.length;
  INDENTED.lastIndex = contentIndex;
  if (!INDENTED.test(text) || isBlankLineAt(text, contentIndex) || startsNestedListItem(text, contentIndex)) return false;
  if (previousIndentedCode) return true;
  if (listContinuationIndent(text, contentIndex) > 0) return false;
  if (index === 0) return true;
  const previousLineEnd = index - 1;
  const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
  const previousPrefix = BLOCKQUOTE_PREFIX.exec(text.slice(previousLineStart, previousLineEnd))?.[0] ?? "";
  return text.slice(previousLineStart + previousPrefix.length, previousLineEnd).trim() === "";
}

/** Indentation occupied by the content of a surrounding list item, or zero. */
function listContinuationIndent(text: string, index: number): number {
  const currentLine = text.slice(index, lineEnd(text, index));
  const currentIndent = /^( *)/.exec(currentLine)?.[0].length ?? 0;
  if (currentIndent < 4) return 0;

  let previousLineEnd = index - 1;
  let scannedLines = 0;
  while (previousLineEnd >= 0 && scannedLines < LIST_CONTINUATION_SCAN_LIMIT) {
    scannedLines += 1;
    const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
    const previousLine = text.slice(previousLineStart, previousLineEnd);
    if (previousLine.trim()) {
      const listItem = /^( *)(?:[-+*]|\d{1,9}[.)])[ \t]+/.exec(previousLine);
      if (listItem) {
        const contentIndent = listItem[0].length;
        return currentIndent >= contentIndent && currentIndent < contentIndent + 4
          ? contentIndent
          : 0;
      }
      if (!/^[ \t]/.test(previousLine)) return 0;
    }
    previousLineEnd = previousLineStart - 1;
  }
  return 0;
}

/** A four-space list marker continues a surrounding list instead of opening indented code. */
function startsNestedListItem(text: string, index: number): boolean {
  const currentLine = text.slice(index, lineEnd(text, index));
  const current = /^( {4,})(?:[-+*]|\d{1,9}[.)])[ \t]+/.exec(currentLine);
  if (!current) return false;
  const currentIndent = current[1].length;

  let previousLineEnd = index - 1;
  while (previousLineEnd >= 0) {
    const previousLineStart = text.lastIndexOf("\n", previousLineEnd - 1) + 1;
    const previousLine = text.slice(previousLineStart, previousLineEnd);
    if (previousLine.trim()) {
      const parent = /^( *)(?:[-+*]|\d{1,9}[.)])[ \t]+/.exec(previousLine);
      if (!parent) return false;
      const parentIndent = parent[1].length;
      return currentIndent === parentIndent ||
        (currentIndent >= parentIndent + 2 && currentIndent <= parentIndent + 4);
    }
    previousLineEnd = previousLineStart - 1;
  }
  return false;
}

/** A list item starts a new block, so inline code cannot continue into it. */
function startsListItem(text: string, index: number): boolean {
  CONTAINER.lastIndex = index;
  CONTAINER.exec(text);
  const prefix = text.slice(index, CONTAINER.lastIndex);
  return /(?:[-*+]|\d{1,9}[.)])[ \t]+/.test(prefix) || startsNestedListItem(text, index);
}

/** Whether this line contains only whitespace. */
function isBlankLineAt(text: string, index: number): boolean {
  return text.slice(index, lineEnd(text, index)).trim() === "";
}

/** Index just past the closing fence, or the text end when the fence never closes. The closer must sit at the opener's quote depth. */
function fenceEnd(
  text: string,
  index: number,
  marker: string,
  depth: number,
  listIndent = 0,
): number {
  let newline = text.indexOf("\n", index);
  while (newline >= 0) {
    const start = newline + 1;
    const next = text.indexOf("\n", start);
    const end = next < 0 ? text.length : next;
    const closing = FENCE_CLOSE.exec(text.slice(start + listIndent, end));
    if (closing && quoteDepth(closing[1]) === depth && closing[2].length >= marker.length && closing[2][0] === marker[0]) {
      return Math.min(end + 1, text.length);
    }
    newline = next;
  }
  return text.length;
}
