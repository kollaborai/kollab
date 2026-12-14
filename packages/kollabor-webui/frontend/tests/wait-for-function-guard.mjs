// Playwright calls a waitForFunction predicate without awaiting it. An async predicate (or one
// that returns a Promise) is truthy at once, so the wait checks nothing (#2893). Poll async page
// checks with until() and page.evaluate() instead.
const ASYNC_PREDICATE = /waitForFunction\(\s*(?:async\b|(?:\([^()]*\)|[\w$]+)\s*=>\s*new Promise\b)/g;

/** Line numbers of waitForFunction calls in `source` whose predicate is async or returns a Promise. */
export function asyncWaitForFunctionLines(source) {
  return [...source.matchAll(ASYNC_PREDICATE)].map((match) => source.slice(0, match.index).split("\n").length);
}
