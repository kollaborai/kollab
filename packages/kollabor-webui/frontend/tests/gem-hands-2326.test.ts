import { describe, expect, it, vi } from "vitest";
import { EYE_STYLES, HAT_STYLES, SEASONS, type Activity, type FaceFrame } from "../src/components/gems/gem-face";
import { drawKeyHands } from "../src/components/gems/gem-props";
import { ACTIVITY_OF, ROUTINES, ROUTINE_MODES, pickRoutine } from "../src/components/gems/gem-routines";
import type { RoutineClock } from "../src/components/gems/routines/kit";

/** What the functions that draw a hand paint, step by step, with the arguments and in the frames that they get here. */
const own = vi.hoisted(() => {
  const state = {
    steps: undefined as string[] | undefined,
    seen: new Set<string>(),
    watched: <A extends unknown[]>(draw: (...args: A) => void) => (...args: A) => {
      state.steps = [];
      draw(...args);
      state.seen.add(state.steps.filter((step) => !/^(save|restore|translate|rotate|scale)$/.test(step)).join(" "));
      state.steps = undefined;
    },
  };
  return state;
});
vi.mock("../src/components/gems/routines/kit", async (original) => {
  const kit = await original<typeof import("../src/components/gems/routines/kit")>();
  return { ...kit, hand: own.watched(kit.hand), rimHand: own.watched(kit.rimHand) };
});

/** One frame's filled ellipses for each paint, and whether one of them has a hand's proportions. */
class Hands {
  readonly paints = new Map<unknown, { ellipses: number; hand: boolean }>();

  /** The ellipses in a hand's paint, whatever their own proportions and in whatever order they were drawn. */
  get hands() {
    return [...this.paints.values()].reduce((sum, paint) => sum + (paint.hand ? paint.ellipses : 0), 0);
  }
}

/** A canvas that draws nothing and writes down the filled ellipses: a routine's hands and the laptop's are among them. */
function countingCanvas(count: Hands) {
  const stub = { addColorStop() {}, width: 10 };
  let shapes: boolean[] = []; // one for each ellipse of the path: does it have a hand's proportions?
  const state: Record<string | symbol, unknown> = {
    globalAlpha: 1,
    lineWidth: 1,
    font: "10px sans-serif",
    beginPath: () => void (shapes = []),
    ellipse: (_x: number, _y: number, rx: number, ry: number) => void shapes.push(ry > 0 && Math.abs(rx / ry - 0.042 / 0.027) < 1e-6),
    fill: () => {
      const { ellipses, hand } = count.paints.get(state.fillStyle) ?? { ellipses: 0, hand: false };
      count.paints.set(state.fillStyle, { ellipses: ellipses + shapes.length, hand: hand || shapes.includes(true) });
    },
  };
  return new Proxy(state, {
    get: (s, k) => {
      if (typeof s[k] === "function" || !(k in s)) own.steps?.push(String(k)); // a call; the rest are settings
      return k in s ? s[k] : () => stub;
    },
    set: (s, k, v) => ((s[k] = v), true),
  }) as unknown as CanvasRenderingContext2D;
}

/** The same numbers in every run, in [0, 1). */
function numbers(state: number) {
  return () => (state = (state * 1664525 + 1013904223) % 2 ** 32) / 2 ** 32;
}

/** A gem in the middle of a routine. What a drawing may look at besides is anywhere in the whole range that the engine gives it. */
function frame(c: RoutineClock, activity: Activity, keyHands: boolean | undefined, count: Hands, random: () => number): FaceFrame {
  const pick = <T,>(of: readonly T[]) => of[Math.floor(random() * of.length)];
  const share = () => pick([0, 1, random()]); // both ends, and everything between them
  const side = () => 2 * share() - 1;
  const s = 16 + 200 * random();
  return {
    ctx: countingCanvas(count),
    t: c.t,
    since: c.u + 30 * share(),
    prev: pick(Object.values(ACTIVITY_OF)),
    box: { x: 50 * random(), y: 50 * random(), s },
    anchor: { x: 0.5, y: 0.5, gap: 1.15, view: { x0: -0.2, x1: 1.2, y0: -0.3, y1: 1.1 } },
    shift: { x: side(), y: side() },
    look: { x: side(), y: side() },
    blink: share(),
    activity,
    style: pick(EYE_STYLES).id,
    hat: pick(HAT_STYLES).id,
    season: pick(SEASONS).id,
    rgb: [255 * random(), 255 * random(), 255 * random()],
    dark: pick([true, false]),
    talk: share(),
    desk: c.desk,
    atDesk: pick([true, false]),
    bubble: share(),
    big: s >= 96,
    seed: c.seed,
    still: pick([false, false, true]),
    lid: share(),
    mouthOpen: share(),
    leave: share(),
    deskSide: side(),
    laptopSide: pick([-1, 1]),
    dual: share(),
    hands: { drawn: 0 },
    keyHands,
  };
}

/** Plays a routine for 20 seconds on three gems, each frame drawn in the engine's order, and says whether any frame drew its hands. */
function drawsHands(mode: (typeof ROUTINE_MODES)[number], index: number) {
  const r = ROUTINES[mode][index];
  const random = numbers(index);
  let found = false;
  for (const seed of [0.4, 2.1, 4.7]) {
    for (let u = 0; u <= 20; u += 0.05) {
      const c = { u, t: 100 + u, seed, desk: random() < 0.5 ? 1 : random() };
      const count = new Hands();
      const f = frame(c, ACTIVITY_OF[mode], r.keyHands, count, random);
      r.held?.(f, c);
      r.fx?.(f, c);
      found ||= count.hands > 0;
      own.watched(drawKeyHands)(f);
      expect(count.hands, `${mode}/${r.id} at ${u}`).toBeLessThanOrEqual(2);
    }
  }
  return found;
}

describe("gem routines never give a gem four hands (#2326)", () => {
  it("flags every routine that draws hands, and only those", () => {
    const wrong: string[] = [];
    for (const mode of ROUTINE_MODES) {
      ROUTINES[mode].forEach((r, i) => {
        if (drawsHands(mode, i) !== Boolean(r.hands)) wrong.push(`${mode}/${r.id}: draws hands ${drawsHands(mode, i)}, flagged ${Boolean(r.hands)}`);
      });
    }
    expect(wrong).toEqual([]);
  });

  it("counts every hand of a path, also one with other proportions in a hand's paint", () => {
    const count = new Hands();
    const ctx = countingCanvas(count);
    const fill = (paint: string, ...widths: number[]) => {
      ctx.fillStyle = paint;
      ctx.beginPath();
      for (const rx of widths) ctx.ellipse(10, 10, rx, 2.7, 0, 0, 7);
      ctx.fill();
      return count.hands;
    };
    fill("hand", 3.6); // counts too, once the paint turns out to be a hand's
    expect(fill("hand", 4.2, 4.2, 4.3)).toBe(4);
    expect(fill("cup", 4.3)).toBe(4); // neither a hand's proportions nor its paint
    expect(fill("hand", 3.6)).toBe(5);
    expect(fill("hand")).toBe(5);
  });

  it("draws every hand as one filled shape and nothing else", () => {
    own.seen.clear();
    for (const mode of ROUTINE_MODES) ROUTINES[mode].forEach((_, i) => void drawsHands(mode, i));
    const hand = "beginPath ellipse fill stroke";
    // None or two on the keys, one of a routine, and one of a routine with a white ring.
    expect([...own.seen].sort()).toEqual(["", hand, `${hand} ${hand}`, `beginPath ellipse stroke ${hand}`]);
  });

  it("with its hands full, a gem only picks routines that draw none", () => {
    for (const mode of ROUTINE_MODES) {
      for (let k = 0; k < 200; k += 1) {
        const i = pickRoutine(mode, -1, Math.random, true);
        expect(ROUTINES[mode][i].hands, `${mode}/${ROUTINES[mode][i].id}`).toBeFalsy();
      }
    }
  });
});
