import { describe, expect, it } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

describe("Hand Raised (#2414)", () => {
  it.each([32, 120])("draws a distinct thumb at gem size %i", (size) => {
    const ellipses: number[][] = [];
    const ctx = new Proxy({}, {
      get: (_, key) => key === "ellipse" ? (...args: number[]) => ellipses.push(args) : () => {},
      set: () => true,
    });
    const frame = { ctx, box: { s: size }, rgb: [120, 80, 200], hands: { drawn: 0 } } as never;
    const routine = ROUTINES.stuck.find((entry) => entry.id === "hand-raised")!;
    routine.held!(frame, { u: 1, t: 1, seed: 0, desk: 1 });
    expect(ellipses.length, "the raised palm needs a visible thumb").toBeGreaterThanOrEqual(2);
    expect((frame as { hands: { drawn: number } }).hands.drawn).toBe(1);
  });
});
