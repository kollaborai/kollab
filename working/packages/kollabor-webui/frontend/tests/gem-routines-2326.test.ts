import { describe, expect, it } from "vitest";
import { MODE_OF, ROUTINES, ROUTINE_MODES, pickRoutine, plainLook, rotate, routineSpan, type RoutineMode } from "../src/components/gems/gem-routines";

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
  // The engine's order (routine fx, then drawKeyHands) is checked at runtime by tests/gem-lab-2326.browser.mjs,
  // which fails on any gem with more than two hands in a frame.
  it("draw only in drawKeyHands, not drawProps, and none when keyHands is false or the routine drew its own", async () => {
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
    expect(count(drawKeyHands, { hands: { drawn: 0 } })).toBe(2);
    expect(count(drawKeyHands, { hands: { drawn: 1 } })).toBe(0);
    // Two laptops (Super Mode): only the faced one gets hands.
    expect(count(drawKeyHands, { dual: 1 })).toBe(2);
  });
});

describe("the engine's routine clock (#2326)", () => {
  const fresh = () => ({ mode: null as null | "busy" | "done", index: 0, since: 0, until: 0 });
  const rolls = (...r: number[]) => () => r.shift() ?? 0;

  it("keeps a routine for its whole span, then moves on to another", () => {
    const rt = fresh();
    expect(rotate(rt, "busy", 0, 0, { random: rolls(0.2, 0) })).toBe(true);
    const first = rt.index;
    expect(rt.until).toBeGreaterThan(0);
    expect(rotate(rt, "busy", rt.until - 0.01, 0, { random: rolls(0.7, 0) })).toBe(false);
    expect(rt.index).toBe(first);
    expect(rotate(rt, "busy", rt.until, 0, { random: rolls(0.7, 0) })).toBe(true);
    expect(rt.index).not.toBe(first);
  });

  it("holds Super Mode for its full loop even on the shortest rotation roll", () => {
    const superIndex = ROUTINES.busy.findIndex((r) => r.id === "super-mode");
    let roll = 0;
    while (pickRoutine("busy", -1, () => roll) !== superIndex) roll += 0.001;
    const rt = fresh();
    rotate(rt, "busy", 0, 0, { random: rolls(roll, 0) });
    expect(rt.index).toBe(superIndex);
    expect(rotate(rt, "busy", 9.9, 0, { random: rolls(0.5, 0) })).toBe(false);
    expect(rt.index).toBe(superIndex);
  });

  it("plays one routine per celebration: done waits for the next celebration, not a clock", () => {
    const rt = fresh();
    expect(rotate(rt, "done", 0, 0, { random: rolls(0.3) })).toBe(true);
    const first = rt.index;
    expect(rotate(rt, "done", 1e6, 0, { random: rolls(0.9) })).toBe(false);
    expect(rt.index).toBe(first);
    expect(rotate(rt, "done", 1e6, 1e6, { random: rolls(0.9) })).toBe(true);
  });

  it("drops a routine that draws hands as soon as the gem's hands are full", () => {
    const withHands = ROUTINES.busy.findIndex((r) => r.hands);
    const rt = { mode: "busy" as const, index: withHands, since: 0, until: 100 };
    expect(rotate(rt, "busy", 1, 0, { handsFull: true, random: rolls(0.5, 0) })).toBe(true);
    expect(ROUTINES.busy[rt.index].hands).toBeFalsy();
  });
});

describe("hands taken by a tool (#2326)", () => {
  it("counts a tool still leaving, so a new routine adds no hands on top of it", async () => {
    const { handsTaken } = await import("../src/components/gems/gem-props");
    expect(handsTaken({ activity: "messaging", prev: "idle" }, 5)).toBe(true);
    expect(handsTaken({ activity: "typing", prev: "messaging" }, 0.1)).toBe(true);
    expect(handsTaken({ activity: "typing", prev: "messaging" }, 0.5)).toBe(false);
    expect(handsTaken({ activity: "typing", prev: "idle" }, 0.1)).toBe(false);
  });
});

describe("Super Mode's second laptop (#2326)", () => {
  it("slides in beside the laptop already there, which stays solid", async () => {
    const { drawProps } = await import("../src/components/gems/gem-props");
    const laptops: { x: number; alpha: number }[] = [];
    let mirrored = false;
    const stack: { mirrored: boolean; alpha: number }[] = [];
    const state: Record<string | symbol, unknown> = { globalAlpha: 1 };
    const ctx = new Proxy(state, {
      get: (s, k) => {
        if (k in s) return s[k];
        if (k === "save") return () => stack.push({ mirrored, alpha: s.globalAlpha as number });
        if (k === "restore") return () => {
          const previous = stack.pop()!;
          mirrored = previous.mirrored;
          s.globalAlpha = previous.alpha;
        };
        if (k === "scale") return (x: number) => { if (x === -1) mirrored = !mirrored; };
        if (k === "roundRect") return (x: number, _y: number, width: number, height: number) => {
          // The laptop base is the only rounded rectangle with these dimensions.
          if (width === 60 && Math.abs(height - 4.08) < 1e-9) {
            const center = x + width / 2;
            laptops.push({ x: mirrored ? 120 - center : center, alpha: s.globalAlpha as number });
          }
        };
        return () => ({ addColorStop() {} });
      },
      set: (s, k, v) => ((s[k] = v), true),
    });
    const frame = (dual: number, laptopSide: number) => {
      laptops.length = 0;
      drawProps({ ctx, t: 5, since: 2, seed: 1, box: { x: 0, y: 0, s: 120 }, rgb: [120, 80, 200], desk: 1, deskSide: laptopSide, laptopSide, dual, activity: "typing", still: false } as never);
      return [...laptops].sort((a, b) => a.x - b.x);
    };
    for (const side of [1, -1]) {
      for (const dual of [0.019, 0.021, 0.5, 1]) {
        const drawn = frame(dual, side);
        expect(drawn).toHaveLength(dual < 0.02 ? 1 : 2);
        const offset = dual < 0.02 ? 0 : dual * 120 * 0.12;
        const right = drawn[drawn.length - 1];
        const left = drawn[0];
        const first = side === 1 ? right : left;
        expect(first.x).toBeCloseTo(side === 1 ? 104.4 + offset : 15.6 - offset);
        expect(first.alpha).toBeCloseTo(1);
        if (dual >= 0.02) {
          const second = side === 1 ? left : right;
          expect(second.x).toBeCloseTo(side === 1 ? 15.6 - offset : 104.4 + offset);
          expect(second.alpha).toBeCloseTo(Math.min(1, dual * 1.5));
        }
      }
    }
  });
});

describe("a gem coming back to a mode (#2326)", () => {
  const fresh = () => ({ mode: null as RoutineMode | null, index: 0, since: 0, until: 0 });

  it("does not replay the routine it last showed there, after another mode in between", () => {
    for (const roll of [0, 0.25, 0.5, 0.75, 0.99]) {
      const rt = fresh();
      rotate(rt, "done", 0, 0, { random: () => roll });
      const first = rt.index;
      rotate(rt, "resting", 2, 2, { random: () => roll });
      rotate(rt, "done", 9, 9, { random: () => roll });
      expect(rt.index, `roll ${roll}`).not.toBe(first);
    }
  });

  it("does not replay it after a stretch with no mode (booting, offline)", () => {
    for (const roll of [0, 0.25, 0.5, 0.75, 0.99]) {
      const rt = fresh();
      rotate(rt, "resting", 0, 0, { random: () => roll });
      const first = rt.index;
      rt.mode = null; // what the engine does while an activity has no routines
      rotate(rt, "resting", 5, 5, { random: () => roll });
      expect(rt.index, `roll ${roll}`).not.toBe(first);
    }
  });
});

describe("a saved headshot (#2326)", () => {
  it("is taken only on a plain frame: no routine, or Classic once the body has blended in from the last one", () => {
    expect(plainLook({ mode: null, index: 4, since: 0, until: 9 }, 1, 0.6)).toBe(true);
    expect(plainLook({ mode: "resting", index: 3, since: 0, until: 9 }, 5, 0.6)).toBe(false);
    expect(plainLook({ mode: "resting", index: 0, since: 5, until: 9 }, 5.2, 0.6)).toBe(false);
    expect(plainLook({ mode: "resting", index: 0, since: 5, until: 9 }, 5.7, 0.6)).toBe(true);
  });
});
