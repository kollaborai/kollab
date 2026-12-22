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
  const parents = new Map([[fn.body, null]]);
  const bindings = new Map();
  const returns = [];
  let direct = false;
  const collect = (node, scope = fn.body, declarationKind = null) => {
    if (!node || typeof node.type !== "string") return;
    if (node !== fn.body && FUNCTIONS.has(node.type)) return;
    if (node.type === "BlockStatement" && node !== fn.body) {
      parents.set(node, scope);
      scope = node;
    }
    if (node.type === "VariableDeclarator" && name(node.id)) {
      const target = declarationKind === "var" ? fn.body : scope;
      let names = bindings.get(target);
      if (!names) bindings.set(target, (names = new Map()));
      names.set(node.id.name, isPromise(node.init));
    }
    if (node.type === "ReturnStatement") {
      if (isPromise(node.argument)) direct = true;
      if (name(node.argument)) returns.push({ scope, name: name(node.argument) });
    }
    for (const key of Object.keys(node)) {
      if (SKIP.has(key)) continue;
      for (const child of [node[key]].flat()) {
        if (!child || typeof child.type !== "string") continue;
        collect(child, scope, node.type === "VariableDeclaration" ? node.kind : null);
      }
    }
  };
  collect(fn.body);
  return direct || returns.some(({ scope, name: returned }) => {
    for (let current = scope; current; current = parents.get(current)) {
      if (bindings.get(current)?.has(returned)) return bindings.get(current).get(returned);
    }
    return false;
  });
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
  const scopeParents = new Map();
  const calls = [];
  const bind = (scope, id, fn) => {
    if (!scope || !id) return;
    let bindings = named.get(scope);
    if (!bindings) named.set(scope, (bindings = new Map()));
    bindings.set(id.name, fn);
  };
  const collect = (node, scope = null, varScope = null, declarationKind = null) => {
    if (!node || typeof node.type !== "string") return;
    let lexicalScope = scope;
    if (node.type === "Program") {
      lexicalScope = node;
      scopeParents.set(node, null);
      varScope = node;
    } else if (node.type === "BlockStatement") {
      lexicalScope = node;
      scopeParents.set(node, scope);
    }
    if (node.type === "FunctionDeclaration") bind(scope, node.id, node);
    if (node.type === "VariableDeclarator" && FUNCTIONS.has(node.init?.type)) {
      bind(declarationKind === "var" ? varScope : lexicalScope, node.id, node.init);
    }
    if (node.type === "CallExpression" || node.type === "OptionalCallExpression") {
      const callee = node.callee;
      const method = callee.type === "Identifier"
        ? callee.name
        : callee.computed && callee.property.type === "StringLiteral"
          ? callee.property.value
          : name(callee.property);
      if (method === "waitForFunction") calls.push({ node, scope: lexicalScope });
    }
    const childVarScope = FUNCTIONS.has(node.type) && node.body?.type === "BlockStatement" ? node.body : varScope;
    for (const key of Object.keys(node)) {
      if (SKIP.has(key)) continue;
      for (const child of [node[key]].flat()) {
        if (!child || typeof child.type !== "string") continue;
        collect(child, lexicalScope, childVarScope, node.type === "VariableDeclaration" ? node.kind : null);
      }
    }
  };
  collect(ast.program);
  const lines = [];
  for (const { node, scope } of calls) {
    const arg = node.arguments[0];
    let fn = FUNCTIONS.has(arg?.type) ? arg : undefined;
    for (let current = scope; !fn && current; current = scopeParents.get(current)) {
      fn = named.get(current)?.get(name(arg));
    }
    if (fn && returnsPromise(fn)) lines.push(node.loc.start.line);
  }
  return lines;
}
