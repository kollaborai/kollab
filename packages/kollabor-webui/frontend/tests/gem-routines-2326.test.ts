import { describe, expect, it } from "vitest";
import { MODE_OF, ROUTINES, ROUTINE_MODES, pickRoutine, routineSpan } from "../src/components/gems/gem-routines";

/** A seeded stand-in for Math.random, so the counts below are the same every run. */
function seeded(seed: number) {
  let x = seed;
  return () => {
    x = (x * 1664525 + 1013904223) % 4294967296;
    return x / 4294967296;
  };
}

describe("gem routine shuffle", () => {
  it("never plays the same routine twice in a row", () => {
    const random = seeded(7);
    for (const mode of ROUTINE_MODES) {
      let last = 0;
      for (let i = 0; i < 200; i += 1) {
        const next = pickRoutine(mode, last, random);
        if (ROUTINES[mode].length > 1) expect(next).not.toBe(last);
        expect(next).toBeGreaterThanOrEqual(0);
        expect(next).toBeLessThan(ROUTINES[mode].length);
        last = next;
      }
    }
  });

  it("picks Super Mode about three times as often as an ordinary busy routine", () => {
    const random = seeded(11);
    const busy = ROUTINES.busy;
    const superIndex = busy.findIndex((r) => r.id === "super-mode");
    const counts = new Array(busy.length).fill(0);
    for (let i = 0; i < 30000; i += 1) counts[pickRoutine("busy", -1, random)] += 1;
    const ordinary = counts.filter((_, i) => i !== superIndex && (busy[i].weight ?? 1) === 1);
    const mean = ordinary.reduce((a, b) => a + b, 0) / ordinary.length;
    expect(counts[superIndex] / mean).toBeGreaterThan(2.5);
    expect(counts[superIndex] / mean).toBeLessThan(3.5);
  });

  it("holds a routine for its own span when the gag runs longer than the mode's rotation", () => {
    const superIndex = ROUTINES.busy.findIndex((r) => r.id === "super-mode");
    expect(routineSpan("busy", () => 0, superIndex)).toBeGreaterThanOrEqual(10);
    expect(routineSpan("busy", () => 0, 0)).toBe(6);
  });

  it("holds a celebration for good: done's span is Infinity, never NaN", () => {
    for (const roll of [0, 0.5, 0.99]) expect(routineSpan("done", () => roll)).toBe(Infinity);
  });

  it("gives errors a mode of their own", () => {
    expect(MODE_OF.error).toBe("error");
    expect(ROUTINES.error[0].id).toBe("classic");
    expect(ROUTINES.error.some((r) => r.id === "pound-it" && r.laptop === true)).toBe(true);
  });
});

describe("a routine's hands count on its frame (#2326)", () => {
  it("hand and rimHand each add to the frame's tally, so the laptop's typing hands can step aside", async () => {
    const { hand, rimHand } = await import("../src/components/gems/routines/kit");
    const ctx = new Proxy({} as Record<string | symbol, unknown>, {
      get: (s, k) => (k in s ? s[k] : () => undefined),
      set: (s, k, v) => ((s[k] = v), true),
    });
    const hands = { drawn: 0 };
    const f = { ctx, box: { x: 0, y: 0, s: 100 }, rgb: [120, 80, 200], hands } as never;
    hand(f, 0, 0);
    expect(hands.drawn).toBe(1);
    rimHand(f, 0, 0);
    expect(hands.drawn).toBe(2);
  });
});

describe("the laptop's typing hands (#2326)", () => {
  // The engine's order (routine fx, then the tally turns keyHands off, then drawKeyHands) is checked
  // at runtime by tests/gem-lab-2326.browser.mjs, which fails on any gem with more than two hands in a frame.
  it("draw only in drawKeyHands, not drawProps, and none when keyHands is false", async () => {
    const { drawKeyHands, drawProps } = await import("../src/components/gems/gem-props");
    let hands = 0;
    let handPath = false;
    const ctx = new Proxy({ globalAlpha: 1 } as Record<string | symbol, unknown>, {
      get: (s, k) => {
        if (k in s) return s[k];
        if (k === "beginPath") return () => void (handPath = false);
        if (k === "ellipse") return (_x: number, _y: number, rx: number, ry: number) => void (handPath ||= Math.abs(rx / ry - 0.042 / 0.027) < 1e-9);
        if (k === "fill") return () => void (handPath && (hands += 1));
        return () => ({ addColorStop() {} });
      },
      set: (s, k, v) => ((s[k] = v), true),
    });
    const frame = (extra: object) =>
      ({ ctx, t: 5, since: 2, seed: 1, box: { x: 0, y: 0, s: 120 }, rgb: [120, 80, 200], desk: 1, deskSide: 1, dual: 0, activity: "typing", still: false, ...extra }) as never;
    const count = (draw: (f: never) => void, extra: object = {}) => {
      hands = 0;
      draw(frame(extra));
      return hands;
    };
    expect(count(drawProps)).toBe(0);
    expect(count(drawKeyHands)).toBe(2);
    expect(count(drawKeyHands, { keyHands: false })).toBe(0);
    // Two laptops (Super Mode): only the faced one gets hands.
    expect(count(drawKeyHands, { dual: 1 })).toBe(2);
  });
});
