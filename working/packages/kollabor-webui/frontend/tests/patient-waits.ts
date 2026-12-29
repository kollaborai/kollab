/**
 * `wait` (vi.waitFor or vi.waitUntil) with a limit that only ends a hang, unless the caller sets one. Vitest gives a wait
 * one second, which the first render of a page can use up on a busy computer. The limit is shorter than a test's own in
 * vite.config.ts, so that a wait that fails can say what is missing.
 */
export function patient<W extends (callback: never, options?: never) => unknown>(wait: W): W {
  const options = (asked?: number | object) => (typeof asked === "number" ? asked : { timeout: 60_000, ...asked });
  return ((callback: never, asked?: number | object) => wait(callback, options(asked) as never)) as W;
}
