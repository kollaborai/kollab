import { parse } from "@babel/parser";

// Playwright calls a waitForFunction predicate without awaiting it. An async predicate, or one
// that returns a Promise, is truthy at once, so the wait checks nothing (#2893, #2900). Poll
// async page checks with until() and page.evaluate() instead.

const SKIP = new Set(["loc", "start", "end", "extra", "range", "leadingComments", "trailingComments", "innerComments"]);
const FUNCTIONS = new Set(["ArrowFunctionExpression", "FunctionExpression", "FunctionDeclaration", "ObjectMethod", "ClassMethod"]);
const CHAIN = new Set(["then", "catch", "finally"]);

function walk(node, visit, intoFunctions = true) {
  if (!node || typeof node.type !== "string") return;
  visit(node);
  for (const key of Object.keys(node)) {
    if (SKIP.has(key)) continue;
    for (const child of [node[key]].flat()) {
      if (!child || typeof child.type !== "string") continue;
      if (!intoFunctions && FUNCTIONS.has(child.type)) continue;
      walk(child, visit, intoFunctions);
    }
  }
}

const name = (node) => (node?.type === "Identifier" ? node.name : undefined);

function isPromise(node) {
  while (node && /^TS(As|Satisfies|NonNull)Expression$|^TSTypeAssertion$/.test(node.type)) node = node.expression;
  if (!node) return false;
  if (node.type === "NewExpression") return name(node.callee) === "Promise";
  if (node.type === "ConditionalExpression") return isPromise(node.consequent) || isPromise(node.alternate);
  if (node.type === "LogicalExpression" || node.type === "SequenceExpression") {
    return (node.expressions ?? [node.left, node.right]).some(isPromise);
  }
  if (node.type === "CallExpression" || node.type === "OptionalCallExpression") {
    const callee = node.callee;
    if (name(callee) === "fetch") return true;
    if (callee.type !== "MemberExpression" && callee.type !== "OptionalMemberExpression") return false;
    if (
      !callee.computed &&
      name(callee.property) === "fetch" &&
      ["window", "globalThis", "self"].includes(name(callee.object))
    ) return true;
    return name(callee.object) === "Promise" || (!callee.computed && CHAIN.has(name(callee.property)));
  }
  return false;
}

function returnsPromise(fn) {
  if (fn.async) return true;
  if (fn.body.type !== "BlockStatement") return isPromise(fn.body);
  let found = false;
  walk(fn.body, (node) => { if (node.type === "ReturnStatement" && isPromise(node.argument)) found = true; }, false);
  return found;
}

function plugins(filename) {
  if (/\.tsx$/.test(filename)) return ["typescript", "jsx"];
  if (/\.(ts|mts|cts)$/.test(filename)) return ["typescript"];
  return ["jsx"];
}

/** Line numbers of waitForFunction calls in `source` whose predicate is async or returns a Promise. */
export function asyncWaitForFunctionLines(source, filename = "snippet.mjs") {
  if (!source.includes("waitForFunction")) return []; // parsing every test file takes seconds
  let ast;
  try {
    ast = parse(source, {
      sourceType: "module",
      plugins: plugins(filename),
      allowAwaitOutsideFunction: true,
      allowReturnOutsideFunction: true,
    });
  } catch (error) {
    throw new Error(`${filename} does not parse, so the waitForFunction guard cannot check it: ${error.message}`);
  }
  const named = new Map();
  walk(ast.program, (node) => {
    if (node.type === "FunctionDeclaration" && node.id) named.set(node.id.name, node);
    if (node.type === "VariableDeclarator" && name(node.id) && FUNCTIONS.has(node.init?.type)) named.set(node.id.name, node.init);
  });
  const lines = [];
  walk(ast.program, (node) => {
    if (node.type !== "CallExpression" && node.type !== "OptionalCallExpression") return;
    const callee = node.callee;
    const method = callee.type === "Identifier" ? callee.name : !callee.computed ? name(callee.property) : undefined;
    if (method !== "waitForFunction") return;
    const arg = node.arguments[0];
    const fn = FUNCTIONS.has(arg?.type) ? arg : named.get(name(arg));
    if (fn && returnsPromise(fn)) lines.push(node.loc.start.line);
  });
  return lines;
}
