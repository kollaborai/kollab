import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse, parseExpression } from "@babel/parser";
import { JSDOM } from "jsdom";

function hasVisibleLoadoutText(text) {
  if (/^\s*\/[^\s]*loadouts?[^\s]*\s*$/i.test(text)) return false;
  if (/^Loadouts?$/i.test(text)) return true;
  if (/(^|[\s("'\[])loadouts?(?=[.,;:!?)\]"']*(?:\s|$))/i.test(text)) return true;
  return /^[^a-z\d_$]*loadouts?[^a-z\d_$]*$/i.test(text);
}

function staticExpressionBindings(source) {
  const declarations = [...source.matchAll(/\b(const|let|var)\s+([\w$]+)\s*=\s*([^;]+);/g)];
  const counts = new Map();
  for (const [, , name] of declarations) counts.set(name, (counts.get(name) ?? 0) + 1);
  const writes = new Map();
  const writePattern = /(?:(?<![\w$.])([\w$]+)\s*(?:\?\?=|\|\|=|&&=|[+\-*/%&|^]?=(?!=|>)|\+\+|--)|(?:\+\+|--)\s*([\w$]+)(?![\w$]))/g;
  for (const match of source.matchAll(writePattern)) {
    const name = match[1] ?? match[2];
    writes.set(name, (writes.get(name) ?? 0) + 1);
  }
  const bindings = { values: new Map(), choices: new Map(), expressions: new Map(), functions: new Map() };
  for (const [, kind, name, expression] of declarations) {
    if (counts.get(name) !== 1) continue;
    if (kind !== "const" && writes.get(name) !== 1) continue;
    let initializer;
    try {
      initializer = parseExpression(expression);
    } catch {
      continue;
    }
    if (
      initializer.type === "ArrowFunctionExpression"
      && initializer.params.length === 0
      && initializer.body.type !== "BlockStatement"
    ) bindings.functions.set(name, initializer.body);
    else {
      const value = staticExpressionValue(expression, bindings);
      if (value !== null) bindings.values.set(name, value);
      else {
        const choices = staticExpressionCandidates(expression, bindings);
        if (choices.length) bindings.choices.set(name, choices);
        else bindings.expressions.set(name, initializer);
      }
    }
  }
  return bindings;
}

function staticExpressionValue(expression, bindings = { values: new Map(), functions: new Map() }) {
  let node;
  try {
    node = parseExpression(expression);
  } catch {
    return null;
  }

  const evaluate = (value) => {
    if (value.type === "StringLiteral") return value.value;
    if (value.type === "Identifier") return bindings.values.get(value.name) ?? null;
    if (value.type === "ParenthesizedExpression") return evaluate(value.expression);
    if (value.type === "TemplateLiteral") {
      let result = value.quasis[0].value.cooked ?? value.quasis[0].value.raw;
      for (let index = 0; index < value.expressions.length; index += 1) {
        const part = evaluate(value.expressions[index]);
        if (part === null) return null;
        result += String(part) + (value.quasis[index + 1].value.cooked ?? value.quasis[index + 1].value.raw);
      }
      return result;
    }
    if (value.type === "ArrayExpression") {
      const elements = value.elements.map((element) => element && evaluate(element));
      return elements.some((element) => element === null) ? null : elements;
    }
    if (value.type === "BinaryExpression" && value.operator === "+") {
      const left = evaluate(value.left);
      const right = evaluate(value.right);
      return left === null || right === null ? null : String(left) + String(right);
    }
    if (value.type === "CallExpression") {
      const { callee } = value;
      if (callee.type === "Identifier" && value.arguments.length === 0) {
        const body = bindings.functions.get(callee.name);
        if (body) return evaluate(body);
      }
      if (
        callee.type === "MemberExpression"
        && !callee.computed
        && callee.property.type === "Identifier"
        && callee.property.name === "join"
        && value.arguments.length <= 1
      ) {
        const items = evaluate(callee.object);
        const separator = value.arguments.length ? evaluate(value.arguments[0]) : ",";
        if (!Array.isArray(items) || separator === null) return null;
        return items.map((item) => item ?? "").join(String(separator));
      }
      if (
        callee.type === "ArrowFunctionExpression"
        && callee.params.length === 0
        && callee.body.type !== "BlockStatement"
        && value.arguments.length === 0
      ) return evaluate(callee.body);
    }
    return null;
  };

  const result = evaluate(node);
  return typeof result === "string" || Array.isArray(result) ? result : null;
}

function staticExpressionCandidates(expression, bindings, depth = 0) {
  if (depth > 12) return [];
  const value = staticExpressionValue(expression, bindings);
  if (typeof value === "string") return [value];

  let node;
  try {
    node = parseExpression(expression);
  } catch {
    return [];
  }

  const candidates = (part) => staticExpressionCandidatesFromNode(part, bindings, depth + 1);
  return candidates(node);
}

function staticExpressionCandidatesFromNode(node, bindings, depth) {
  if (depth > 12) return [];
  if (node.type === "StringLiteral") return [node.value];
  if (node.type === "Identifier") {
    const choices = bindings.choices?.get(node.name);
    if (choices) return choices;
    const value = bindings.values.get(node.name);
    return typeof value === "string" ? [value] : [];
  }
  if (node.type === "ParenthesizedExpression") {
    return staticExpressionCandidatesFromNode(node.expression, bindings, depth + 1);
  }
  if (node.type === "ConditionalExpression") {
    return [
      ...staticExpressionCandidatesFromNode(node.consequent, bindings, depth + 1),
      ...staticExpressionCandidatesFromNode(node.alternate, bindings, depth + 1),
    ];
  }
  if (node.type === "LogicalExpression") {
    return [
      ...staticExpressionCandidatesFromNode(node.left, bindings, depth + 1),
      ...staticExpressionCandidatesFromNode(node.right, bindings, depth + 1),
    ];
  }
  if (node.type === "BinaryExpression" && node.operator === "+") {
    const left = staticExpressionCandidatesFromNode(node.left, bindings, depth + 1);
    const right = staticExpressionCandidatesFromNode(node.right, bindings, depth + 1);
    return left.flatMap((prefix) => right.map((suffix) => prefix + suffix));
  }
  if (node.type === "CallExpression") {
    if (node.callee.type === "Identifier" && node.arguments.length === 0) {
      const body = bindings.functions.get(node.callee.name);
      if (body) return staticExpressionCandidatesFromNode(body, bindings, depth + 1);
    }
    if (
      node.callee.type === "ArrowFunctionExpression"
      && node.callee.params.length === 0
      && node.callee.body.type !== "BlockStatement"
      && node.arguments.length === 0
    ) return staticExpressionCandidatesFromNode(node.callee.body, bindings, depth + 1);
    if (
      node.callee.type === "MemberExpression"
      && !node.callee.computed
      && node.callee.property.type === "Identifier"
      && node.callee.property.name === "join"
      && node.callee.object.type === "ArrayExpression"
      && node.arguments.length <= 1
    ) {
      const elements = node.callee.object.elements.map((element) => element
        ? staticExpressionCandidatesFromNode(element, bindings, depth + 1)
        : [""]);
      if (elements.some((choices) => !choices.length)) return [];
      const separators = node.arguments.length
        ? staticExpressionCandidatesFromNode(node.arguments[0], bindings, depth + 1)
        : [","];
      let arrays = [[]];
      for (const choices of elements) {
        arrays = arrays.flatMap((prefix) => choices.map((choice) => [...prefix, choice]));
      }
      return arrays.flatMap((items) => separators.map((separator) => items.join(separator)));
    }
  }
  if (node.type === "TemplateLiteral") {
    let results = [node.quasis[0].value.cooked ?? node.quasis[0].value.raw];
    for (let index = 0; index < node.expressions.length; index += 1) {
      const parts = staticExpressionCandidatesFromNode(node.expressions[index], bindings, depth + 1);
      if (!parts.length) return [];
      const quasi = node.quasis[index + 1].value.cooked ?? node.quasis[index + 1].value.raw;
      results = results.flatMap((prefix) => parts.map((part) => prefix + part + quasi));
    }
    return results;
  }
  return [];
}

function expressionAlternatives(node, bindings, depth = 0) {
  if (depth > 12) return [[null]];
  if (node.type === "StringLiteral") return [[node.value]];
  if (node.type === "NumericLiteral" || node.type === "BooleanLiteral") return [[String(node.value)]];
  if (node.type === "NullLiteral") return [["null"]];
  if (node.type === "Identifier") {
    const value = bindings.values.get(node.name);
    if (typeof value === "string") return [[value]];
    const expression = bindings.expressions?.get(node.name);
    return expression ? expressionAlternatives(expression, bindings, depth + 1) : [[null]];
  }
  if (node.type === "ParenthesizedExpression") {
    return expressionAlternatives(node.expression, bindings, depth + 1);
  }
  if (node.type === "BinaryExpression" && node.operator === "+") {
    const left = expressionAlternatives(node.left, bindings, depth + 1);
    const right = expressionAlternatives(node.right, bindings, depth + 1);
    return left.flatMap((prefix) => right.map((suffix) => {
      const combined = [...prefix];
      if (typeof combined.at(-1) === "string" && typeof suffix[0] === "string") {
        combined[combined.length - 1] += suffix[0];
        combined.push(...suffix.slice(1));
      } else combined.push(...suffix);
      return combined;
    }));
  }
  if (node.type === "ConditionalExpression" || node.type === "LogicalExpression") {
    return [
      ...expressionAlternatives(node.type === "ConditionalExpression" ? node.consequent : node.left, bindings, depth + 1),
      ...expressionAlternatives(node.type === "ConditionalExpression" ? node.alternate : node.right, bindings, depth + 1),
    ];
  }
  if (node.type === "TemplateLiteral") {
    let alternatives = [[node.quasis[0].value.cooked ?? node.quasis[0].value.raw]];
    for (let index = 0; index < node.expressions.length; index += 1) {
      const expressions = expressionAlternatives(node.expressions[index], bindings, depth + 1);
      const quasi = node.quasis[index + 1].value.cooked ?? node.quasis[index + 1].value.raw;
      alternatives = alternatives.flatMap((prefix) => expressions.map((parts) => {
        const combined = [...prefix];
        if (typeof combined.at(-1) === "string" && typeof parts[0] === "string") {
          combined[combined.length - 1] += parts[0];
          combined.push(...parts.slice(1));
        } else combined.push(...parts);
        if (typeof combined.at(-1) === "string") combined[combined.length - 1] += quasi;
        else combined.push(quasi);
        return combined;
      }));
    }
    return alternatives;
  }
  if (
    node.type === "CallExpression"
    && node.callee.type === "MemberExpression"
    && !node.callee.computed
    && node.callee.property.name === "join"
    && node.callee.object.type === "ArrayExpression"
    && (node.arguments.length === 0 || (node.arguments.length === 1 && node.arguments[0].type === "StringLiteral"))
  ) {
    const separator = node.arguments[0]?.value ?? ",";
    let alternatives = [[]];
    node.callee.object.elements.forEach((element, index) => {
      const items = element && element.type !== "SpreadElement"
        ? expressionAlternatives(element, bindings, depth + 1)
        : [[null]];
      alternatives = alternatives.flatMap((prefix) => items.map((parts) => (
        appendParts(index ? appendParts(prefix, [separator]) : prefix, parts)
      )));
    });
    return alternatives;
  }
  if (
    node.type === "NewExpression"
    && (
      (node.callee.type === "Identifier" && node.callee.name === "Text")
      || (
        node.callee.type === "MemberExpression"
        && !node.callee.computed
        && node.callee.property.name === "Text"
        && ["window", "globalThis", "self"].includes(node.callee.object.name)
      )
    )
  ) {
    return node.arguments.length
      ? expressionAlternatives(node.arguments[0], bindings, depth + 1)
      : [[""]];
  }
  return [[null]];
}

function appendParts(left, right) {
  const combined = [...left];
  if (typeof combined.at(-1) === "string" && typeof right[0] === "string") {
    combined[combined.length - 1] += right[0];
    combined.push(...right.slice(1));
  } else combined.push(...right);
  return combined;
}

// True when text built from `parts` (fixed strings, and null for a runtime value that can be any text)
// can contain `term` as a whole word, spelled with at least one runtime value and one fixed character.
function partsCanSpellTerm(parts, term) {
  const flat = parts.flatMap((part) => part === null ? [null] : [...part.toLowerCase()]);
  if (flat.length > 4000) return false;
  const isWord = (char) => typeof char === "string" && /[a-z\d_$]/.test(char);
  const spell = (from, at, usedValue, usedFixed) => {
    if (at === term.length) return usedValue && usedFixed && !isWord(flat[from]);
    if (from >= flat.length) return false;
    if (flat[from] === null) {
      for (let take = 0; take <= term.length - at; take += 1) {
        if (spell(from + 1, at + take, true, usedFixed)) return true;
      }
      return false;
    }
    return flat[from] === term[at] && spell(from + 1, at + 1, usedValue, true);
  };
  for (let start = 0; start < flat.length; start += 1) {
    if (isWord(flat[start - 1])) continue;
    if (spell(start, 0, false, false)) return true;
  }
  return false;
}

function visibleSinkExpressionHit(expression, bindings, includeContext = false) {
  const resolved = staticExpressionValue(expression, bindings);
  if (resolved !== null) {
    const text = String(resolved);
    if (hasVisibleLoadoutText(text)) return text;
  }
  let node;
  try {
    node = parseExpression(expression);
  } catch {
    return false;
  }
  const alternatives = expressionAlternatives(node, bindings);
  for (const parts of alternatives) {
    if (!parts.includes(null)) {
      const text = parts.join("");
      if (hasVisibleLoadoutText(text)) return text;
      continue;
    }
    const unknowns = parts.flatMap((part, index) => part === null ? [index] : []);
    const canCompleteTerm = (before, after, term) => {
      for (let leftLength = 0; leftLength < term.length; leftLength += 1) {
        const prefix = term.slice(0, leftLength);
        if (prefix && !before.toLowerCase().endsWith(prefix)) continue;
        const preceding = before.slice(0, before.length - prefix.length);
        if (/[a-z\d_$]$/i.test(preceding)) continue;
        for (let rightLength = 0; rightLength <= term.length - leftLength; rightLength += 1) {
          if (leftLength + rightLength < 1) continue;
          const suffix = rightLength ? term.slice(-rightLength) : "";
          if (suffix && !after.toLowerCase().startsWith(suffix)) continue;
          const following = after.slice(suffix.length);
          if (/[a-z\d_$]/i.test(following[0] ?? "")) continue;
          return includeContext
            ? `${before.slice(0, before.length - prefix.length)}${term}${after.slice(suffix.length)}`
            : `${prefix}\${...}${suffix}`;
        }
      }
      return false;
    };
    for (let start = 0; start < unknowns.length; start += 1) {
      const previousUnknown = unknowns[start - 1] ?? -1;
      const before = parts.slice(previousUnknown + 1, unknowns[start]).join("");
      for (let end = start; end < unknowns.length; end += 1) {
        const nextUnknown = unknowns[end + 1] ?? parts.length;
        const after = parts.slice(unknowns[end] + 1, nextUnknown).join("");
        for (const term of ["loadout", "loadouts"]) {
          const hit = canCompleteTerm(before, after, term);
          if (hit) return hit;
        }
      }
    }
    for (const term of ["loadout", "loadouts"]) {
      if (partsCanSpellTerm(parts, term)) return parts.map((part) => part ?? "${...}").join("");
    }
  }
  return false;
}

function visibleHtmlSinkExpressionHit(expression, bindings) {
  let node;
  try {
    node = parseExpression(expression);
  } catch {
    return false;
  }
  const dynamicMarker = "__KOLLAB_DYNAMIC_2349__";
  for (const parts of expressionAlternatives(node, bindings)) {
    const html = parts.map((part) => part ?? dynamicMarker).join("");
    for (const text of htmlVisibleTexts(html)) {
      if (!text.includes(dynamicMarker)) {
        if (hasVisibleLoadoutText(text)) return text;
        continue;
      }
      const escaped = text
        .replaceAll("\\", "\\\\")
        .replaceAll("`", "\\`")
        .replaceAll("${", "\\${")
        .replaceAll(dynamicMarker, "${__kollab_dynamic__}");
      const hit = visibleSinkExpressionHit(`\`${escaped}\``, bindings);
      if (hit) return hit;
    }
  }
  return false;
}

function templateMayRenderLoadout(template, bindings, sourceBefore = "") {
  const body = template.slice(1, -1);
  const quasis = [];
  const expressions = [];
  let start = 0;
  let depth = 0;
  let expressionStart = -1;
  let quote = "";
  for (let index = 0; index < body.length; index += 1) {
    const character = body[index];
    if (character === "\\") {
      index += 1;
      continue;
    }
    if (quote) {
      if (character === quote) quote = "";
      continue;
    }
    if (depth > 0 && (character === "\"" || character === "'" || character === "`")) {
      quote = character;
      continue;
    }
    if (body.startsWith("${", index)) {
      if (depth === 0) {
        quasis.push(body.slice(start, index));
        expressionStart = index + 2;
        start = expressionStart;
      }
      depth += 1;
      index += 1;
      continue;
    }
    if (character === "}" && depth > 0) {
      depth -= 1;
      if (depth === 0) {
        expressions.push(body.slice(expressionStart, index));
        start = index + 1;
      }
    }
  }
  if (!expressions.length) return false;
  quasis.push(body.slice(start));

  const staticExpression = (expression) => staticExpressionValue(expression, bindings);
  const expressionCandidates = expressions.map((expression) =>
    staticExpressionCandidates(expression, bindings));
  if (expressionCandidates.every((choices) => choices.length > 0)) {
    let renderings = [""];
    for (let index = 0; index < expressions.length; index += 1) {
      renderings = renderings.flatMap((prefix) => expressionCandidates[index].map(
        (choice) => prefix + quasis[index] + choice,
      ));
      if (renderings.length > 256) return "loadout (too many template alternatives to check)";
    }
    renderings = renderings.map((rendering) => rendering + quasis.at(-1));
    const hit = renderings.find(hasVisibleLoadoutText);
    if (hit) return hit;
  }
  const resolved = quasis.map((quasi, index) => quasi + (staticExpression(expressions[index] ?? "") ?? ""));
  const joined = resolved.join("");
  if (hasVisibleLoadoutText(joined)) return joined;
  if (/^\s*\/[^\s]*\s*$/.test(joined)) return false;

  const terms = ["loadout", "loadouts"];
  const chunks = [];
  for (let index = 0; index < expressions.length; index += 1) {
    chunks.push(quasis[index]);
    const value = staticExpression(expressions[index]);
    chunks.push(value === null ? null : String(value));
  }
  chunks.push(quasis.at(-1));

  const unknowns = chunks.flatMap((chunk, index) => chunk === null ? [index] : []);
  const visibleSink = /\b(?:textContent|innerText)\s*=\s*$/.test(sourceBefore);
  const canCompleteTerm = (before, after, term) => {
    for (let leftLength = 0; leftLength < term.length; leftLength += 1) {
      const prefix = term.slice(0, leftLength);
      if (prefix && !before.toLowerCase().endsWith(prefix)) continue;
      const preceding = before.slice(0, before.length - prefix.length);
      if (/[a-z\d_$]$/i.test(preceding)) continue;
      for (let rightLength = 0; rightLength <= term.length - leftLength; rightLength += 1) {
        if (leftLength + rightLength < (visibleSink ? 1 : 3)) continue;
        if (leftLength === 0 && (!before.length || !/[a-z]/i.test(before)) && !visibleSink) continue;
        const suffix = rightLength ? term.slice(-rightLength) : "";
        if (suffix && !after.toLowerCase().startsWith(suffix)) continue;
        const following = after.slice(suffix.length);
        if (/[a-z\d_$]/i.test(following[0] ?? "")) continue;
        return `${prefix}\${...}${suffix}`;
      }
    }
    return false;
  };

  for (let start = 0; start < unknowns.length; start += 1) {
    const firstUnknown = unknowns[start];
    const previousUnknown = unknowns[start - 1] ?? -1;
    const before = chunks.slice(previousUnknown + 1, firstUnknown).join("");
    for (let end = start; end < unknowns.length; end += 1) {
      const lastUnknown = unknowns[end];
      const nextUnknown = unknowns[end + 1] ?? chunks.length;
      const after = chunks.slice(lastUnknown + 1, nextUnknown).join("");
      for (const term of terms) {
        const hit = canCompleteTerm(before, after, term);
        if (hit) return hit;
      }
    }
  }

  // Static template fragments separated by unresolved expressions can still
  // be assembled into the forbidden word. Treat the expressions as arbitrary
  // gaps and fail closed when all authored letters fit, in order, in the term.
  const staticLetters = quasis.join("").replace(/[^a-z]/gi, "").toLowerCase();
  const fitsInOrder = (letters, term) => {
    let offset = 0;
    for (const letter of letters) {
      offset = term.indexOf(letter, offset);
      if (offset < 0) return false;
      offset += 1;
    }
    return true;
  };
  const possibleTerm = visibleSink
    && terms.find((term) => staticLetters && fitsInOrder(staticLetters, term));
  if (possibleTerm) return `template fragments can form ${possibleTerm}`;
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

function visibleSinkCallHits(source, bindings) {
  const ast = parse(source, {
    sourceType: "unambiguous",
    allowReturnOutsideFunction: true,
    errorRecovery: true,
  });
  const hits = [];
  const assignedText = new Map();
  const textNodeNames = new Set();
  const isTextNodeFactory = (node) => (
    node?.type === "NewExpression"
      ? node.callee?.type === "Identifier" && node.callee.name === "Text"
      : node?.type === "CallExpression"
        && node.callee?.type === "MemberExpression"
        && node.callee.property?.name === "createTextNode"
  );
  const collectTextNodeNames = (node) => {
    if (!node || typeof node !== "object") return;
    if (
      node.type === "VariableDeclarator"
      && node.id?.type === "Identifier"
      && isTextNodeFactory(node.init)
    ) textNodeNames.add(node.id.name);
    if (
      node.type === "AssignmentExpression"
      && node.operator === "="
      && node.left?.type === "Identifier"
      && isTextNodeFactory(node.right)
    ) textNodeNames.add(node.left.name);
    for (const value of Object.values(node)) {
      if (Array.isArray(value)) value.forEach(collectTextNodeNames);
      else if (value && typeof value === "object") collectTextNodeNames(value);
    }
  };
  collectTextNodeNames(ast.program);
  const visit = (node) => {
    if (!node || typeof node !== "object") return;
    if (
      node.type === "AssignmentExpression"
      && ["=", "+="].includes(node.operator)
      && node.left?.type === "MemberExpression"
    ) {
      const { left } = node;
      const property = left.computed ? left.property?.value : left.property?.name;
      const isTextNodeValue = ["data", "nodeValue"].includes(property)
        && (
          (left.object?.type === "Identifier" && textNodeNames.has(left.object.name))
          || isTextNodeFactory(left.object)
        );
      if (
        ["textContent", "innerText", "title", "innerHTML", "outerHTML"].includes(property)
        || isTextNodeValue
      ) {
        const target = `${source.slice(left.object.start, left.object.end)}.${property}`;
        const right = source.slice(node.right.start, node.right.end);
        const expression = node.operator === "+=" && assignedText.has(target)
          ? `(${assignedText.get(target)}) + (${right})`
          : right;
        const hit = ["innerHTML", "outerHTML"].includes(property)
          ? visibleHtmlSinkExpressionHit(expression, bindings)
          : visibleSinkExpressionHit(expression, bindings, node.operator === "+=");
        if (hit) hits.push(hit);
        assignedText.set(target, expression);
      }
    }
    if (
      (node.type === "CallExpression" || node.type === "OptionalCallExpression")
      && node.callee?.type === "MemberExpression"
    ) {
      const { callee, arguments: args } = node;
      const method = callee.computed ? callee.property?.value : callee.property?.name;
      let textArguments = [];
      if (["append", "prepend", "replaceChildren", "appendChild", "before", "after", "replaceWith"].includes(method)) {
        textArguments = args;
      } else if (["insertBefore", "replaceChild"].includes(method)) {
        textArguments = args.slice(0, 1);
      } else if (method === "insertAdjacentText") {
        textArguments = args.slice(1, 2);
      } else if (method === "insertAdjacentHTML") {
        textArguments = args.slice(1, 2);
      } else if (method === "setAttribute") {
        const attribute = args[0]?.type === "StringLiteral" ? args[0].value.toLowerCase() : "";
        if (["title", "aria-label", "placeholder", "alt"].includes(attribute)) {
          textArguments = args.slice(1, 2);
        }
      }
      const expressions = textArguments.flatMap((argument) => {
        if (
          argument.type === "CallExpression"
          && argument.callee?.type === "MemberExpression"
          && argument.callee.property?.name === "createTextNode"
        ) return argument.arguments.map((text) => source.slice(text.start, text.end));
        if (argument.type === "SpreadElement") {
          const spread = source.slice(argument.argument.start, argument.argument.end);
          const resolved = staticExpressionValue(spread, bindings);
          if (Array.isArray(resolved)) {
            return resolved.map((value) => JSON.stringify(String(value ?? "")));
          }
          return ["__kollab_dynamic_spread__"];
        }
        return [source.slice(argument.start, argument.end)];
      });
      if (expressions.length) {
        const expression = expressions.map((part) => `(${part})`).join(" + ");
        const hit = method === "insertAdjacentHTML"
          ? visibleHtmlSinkExpressionHit(expression, bindings)
          : visibleSinkExpressionHit(expression, bindings);
        if (hit) hits.push(hit);
      }
    }
    for (const value of Object.values(node)) {
      if (Array.isArray(value)) value.forEach(visit);
      else if (value && typeof value === "object") visit(value);
    }
  };
  visit(ast.program);
  return hits;
}

const domTextCallees = new Set([
  "Text", "append", "appendChild", "createElement", "createTextNode", "h", "insertAdjacentHTML",
  "insertAdjacentText", "jsx", "jsxs", "_jsx", "_jsxs", "prepend", "replaceChildren", "setAttribute",
]);

function isInternalLoadoutValue(node) {
  if (node.type === "StringLiteral") return /^loadouts?$/.test(node.value);
  return node.type === "TemplateLiteral"
    && node.expressions.length === 0
    && /^loadouts?$/.test(node.quasis[0].value.cooked);
}

function javaScriptLiterals(source) {
  // The quote-pairing regex mis-pairs quotes inside regular expressions and nested templates, which hides
  // whole stretches of a bundle. The parse tree gives the real literals. A lowercase loadout value passed
  // to a plain function call is an internal value, not label text, unless the callee writes DOM text.
  const ast = parse(source, { sourceType: "unambiguous", allowReturnOutsideFunction: true, errorRecovery: true });
  const literals = [];
  const internalArguments = new Set();
  const visit = (node) => {
    if (Array.isArray(node)) {
      for (const child of node) visit(child);
      return;
    }
    if (!node || typeof node.type !== "string") return;
    if (node.type === "CallExpression" || node.type === "NewExpression") {
      const name = node.callee.type === "Identifier" ? node.callee.name : node.callee.property?.name;
      if (!domTextCallees.has(name)) {
        for (const argument of node.arguments) {
          if (isInternalLoadoutValue(argument)) internalArguments.add(argument.start);
        }
      }
    }
    if (node.type === "StringLiteral" || node.type === "TemplateLiteral") {
      literals.push({ 0: source.slice(node.start, node.end), index: node.start });
    }
    for (const key of Object.keys(node)) {
      if (key !== "loc") visit(node[key]);
    }
  };
  visit(ast.program);
  return literals
    .map((literal) => ({ ...literal, internal: internalArguments.has(literal.index) }))
    .sort((left, right) => left.index - right.index);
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
      const expressionBindings = staticExpressionBindings(scanSource);
      if (/\.js$/i.test(entry.name)) {
        for (const hit of visibleSinkCallHits(scanSource, expressionBindings)) {
          hits.push(`${path.relative(directory, file)}: ${hit}`);
        }
      }
      for (const match of scanSource.matchAll(/\b(?:textContent|innerText|title|innerHTML|outerHTML)\s*=\s*([^;\n]+)/g)) {
        const isHtmlSink = /\b(?:innerHTML|outerHTML)\s*=/.test(match[0]);
        const hit = isHtmlSink
          ? visibleHtmlSinkExpressionHit(match[1].trim(), expressionBindings)
          : visibleSinkExpressionHit(match[1].trim(), expressionBindings);
        if (hit) hits.push(`${path.relative(directory, file)}: ${hit}`);
      }
      const declarationCounts = new Map();
      for (const [, name] of scanSource.matchAll(/\b(?:const|let|var)\s+([\w$]+)\s*=/g)) {
        declarationCounts.set(name, (declarationCounts.get(name) ?? 0) + 1);
      }
      const visibleVariableSinks = new Set();
      const visibleSinkReferences = /\b(?:textContent|innerText|title)\s*=\s*([\w$]+)\b|\.(?:append|prepend|replaceChildren|appendChild|insertAdjacentText)\s*\(\s*([\w$]+)\b|\.setAttribute\s*\(\s*[\"'](?:title|aria-label|placeholder|alt)[\"']\s*,\s*([\w$]+)\b/g;
      for (const match of scanSource.matchAll(visibleSinkReferences)) {
        const name = match[1] ?? match[2] ?? match[3];
        if (name) visibleVariableSinks.add(name);
      }
      const htmlSinkReferences = /\b(?:innerHTML|outerHTML)\s*=\s*([\w$]+)\b|\.insertAdjacentHTML\s*\(\s*([\w$]+)\b/g;
      for (const match of scanSource.matchAll(htmlSinkReferences)) {
        const name = match[1] ?? match[2];
        if (name) visibleVariableSinks.add(name);
      }
      const literals = /\.js$/i.test(entry.name)
        ? javaScriptLiterals(scanSource)
        : [...scanSource.matchAll(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`/gs)];
      const values = literals.map((literal) => decodeJavaScriptEscapes(literal[0].slice(1, -1)));
      for (let index = 0; index < literals.length; index += 1) {
        const literal = literals[index];
        const text = values[index];
        const sourceBefore = scanSource.slice(Math.max(0, literal.index - 120), literal.index);
        const templateSourceBefore = literal[0].startsWith("`")
          && !/(?:textContent|innerText)\s*=\s*$/.test(sourceBefore)
          ? sourceBefore.match(/\b(?:const|let|var)\s+([\w$]+)\s*=\s*$/)
          : null;
        const variableName = templateSourceBefore?.[1];
        const variableReachesVisibleSink = variableName
          && declarationCounts.get(variableName) === 1
          && visibleVariableSinks.has(variableName);
        const isComparedValue = /^loadouts?$/i.test(text)
          && /(?:===|!==|==|!=)\s*$/.test(scanSource.slice(0, literal.index));
        let templateHit = literal[0].startsWith("`")
          && templateMayRenderLoadout(literal[0], expressionBindings, sourceBefore);
        if (!templateHit && variableReachesVisibleSink) {
          templateHit = templateMayRenderLoadout(
            literal[0], expressionBindings, "document.body.textContent = ",
          );
        }
        if ((hasVisibleLoadoutText(text) || templateHit) && !isComparedValue && !literal.internal) {
          const visibleText = typeof templateHit === "string" ? templateHit : text;
          const term = /loadouts?/i.exec(visibleText);
          const index = term?.index ?? -1;
          const excerpt = visibleText.length > 200
            ? `${visibleText.slice(Math.max(0, index - 80), index + 120)}…`
            : visibleText;
          hits.push(`${path.relative(directory, file)}: ${excerpt}`);
        }

        let combined = text;
        let last = index;
        while (last + 1 < literals.length) {
          const gap = scanSource.slice(
            literals[last].index + literals[last][0].length,
            literals[last + 1].index,
          );
          if (!/^\s*(?:\+\s*|,\s*|\.concat\s*\(\s*\[?\s*|\]\s*\.concat\s*\(\s*\[\s*)$/.test(gap)) break;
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
