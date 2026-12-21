import { describe, expect, it } from "vitest";
import { asyncWaitForFunctionLines } from "./wait-for-function-guard.mjs";

// Every form below hands Playwright a predicate it does not await (#2900).
const flagged = [
  ["an async arrow", "await page.waitForFunction(async () => true);"],
  ["an arrow to new Promise", "await page.waitForFunction(() => new Promise((resolve) => resolve(true)));"],
  ["a direct fetch call", "await page.waitForFunction(() => fetch('/status'));"],
  ["a computed waitForFunction property", "await page['waitForFunction'](async () => true);"],
  [
    "a block-bodied arrow returning a stored Promise",
    "await page.waitForFunction(() => { const request = fetch('/status'); return request; });",
  ],
  [
    "a block-bodied arrow that returns a Promise",
    "await page.waitForFunction(() => {\n  const open = indexedDB.open('db');\n  return new Promise((resolve) => resolve(open));\n});",
  ],
  ["a function that returns a then chain", "await page.waitForFunction(function () { return fetch('/x').then((r) => r.ok); });"],
  ["an async function passed by name", "const ready = async () => true;\nawait page.waitForFunction(ready);"],
  ["a Promise-returning function passed by name", "function ready() { return Promise.resolve(true); }\nawait page.waitForFunction(ready);"],
  [
    "a Promise-returning function when a safe binding shadows its name later",
    "const ready = async () => true;\nawait page.waitForFunction(ready);\nfunction other() {\n  const ready = () => window.ready;\n  return ready();\n}",
  ],
];

const allowed = [
  ["a plain arrow", "await page.waitForFunction(() => window.ready === true);"],
  ["a block that only builds a Promise in a callback", "await page.waitForFunction(() => { setTimeout(() => new Promise(() => {}), 0); return true; });"],
  ["a string predicate", "await page.waitForFunction('window.ready');"],
  ["a plain function passed by name", "const ready = () => window.ready;\nawait page.waitForFunction(ready, null, { timeout: 5000 });"],
];

describe("waitForFunction guard forms (#2900)", () => {
  it.each(flagged)("flags %s", (_name, source) => {
    expect(asyncWaitForFunctionLines(source)).toHaveLength(1);
  });

  it.each(allowed)("allows %s", (_name, source) => {
    expect(asyncWaitForFunctionLines(source)).toEqual([]);
  });

  it("reports the line of the call", () => {
    expect(asyncWaitForFunctionLines("const a = 1;\n\nawait page.waitForFunction(async () => a);")).toEqual([3]);
  });
});
