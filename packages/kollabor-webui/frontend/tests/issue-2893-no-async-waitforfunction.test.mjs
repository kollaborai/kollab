import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "@babel/parser";
import test from "node:test";

const testsRoot = path.dirname(fileURLToPath(import.meta.url));

function testFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const entryPath = path.join(directory, entry.name);
    if (entry.isDirectory()) return testFiles(entryPath);
    return entry.isFile() && entry.name.endsWith(".mjs") ? [entryPath] : [];
  });
}

function returnsPromise(predicate) {
  if (predicate?.async) return true;
  const expression = predicate?.body?.type === "BlockStatement"
    ? predicate.body.body.find((statement) => statement.type === "ReturnStatement")?.argument
    : predicate?.body;
  return expression?.type === "NewExpression" && expression.callee?.name === "Promise" ||
    expression?.type === "CallExpression" &&
    expression.callee?.type === "MemberExpression" &&
    expression.callee.object?.name === "Promise";
}

function asyncWaitForFunctionCalls(node, calls = []) {
  if (!node || typeof node !== "object") return calls;
  if (
    node.type === "CallExpression" &&
    node.callee?.type === "MemberExpression" &&
    node.callee.property?.name === "waitForFunction" &&
    returnsPromise(node.arguments[0])
  ) {
    calls.push(node.loc.start.line);
  }
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) value.forEach((child) => asyncWaitForFunctionCalls(child, calls));
    else if (value && typeof value === "object") asyncWaitForFunctionCalls(value, calls);
  }
  return calls;
}

test("browser tests do not pass async predicates to Playwright waitForFunction", () => {
  const violations = [];
  for (const file of testFiles(testsRoot)) {
    const source = readFileSync(file, "utf8");
    const ast = parse(source, { sourceType: "unambiguous", plugins: ["jsx", "typescript"] });
    for (const line of asyncWaitForFunctionCalls(ast)) {
      violations.push(`${path.relative(testsRoot, file)}:${line}`);
    }
  }
  assert.deepEqual(violations, [], `Use async page polling for these calls:\n${violations.join("\n")}`);
});
