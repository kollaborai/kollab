import { describe, expect, it, vi } from "vitest";
import type { FaceFrame } from "../src/components/gems/gem-face";
import { drawKeyHands } from "../src/components/gems/gem-props";
import { ACTIVITY_OF, ROUTINES, ROUTINE_MODES, pickRoutine } from "../src/components/gems/gem-routines";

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

function frame(seed: number, count: Hands, keyHands?: boolean, activity: FaceFrame["activity"] = "idle") {
  return {
    ctx: countingCanvas(count),
    t: 0,
    since: 0,
    prev: "idle",
    box: { x: 0, y: 0, s: 120 },
    anchor: { x: 60, y: 60, gap: 20, view: { x0: 0, x1: 120, y0: 0, y1: 120 } },
    shift: { x: 0, y: 0 },
    look: { x: 0, y: 0 },
    blink: 1,
    activity,
    style: "pill",
    hat: "none",
    season: "none",
    rgb: [120, 80, 200],
    dark: true,
    talk: 0,
    desk: 1,
    atDesk: false,
    bubble: 0,
    big: true,
    seed,
    still: false,
    deskSide: 1,
    dual: 0,
    hands: { drawn: 0 },
    keyHands,
  } as FaceFrame;
}

/** Plays a routine for 20 seconds on three gems, each frame drawn in the engine's order, and says whether any frame drew its hands. */
function drawsHands(mode: (typeof ROUTINE_MODES)[number], index: number) {
  const r = ROUTINES[mode][index];
  let found = false;
  for (const seed of [0.4, 2.1, 4.7]) {
    for (let u = 0; u <= 20; u += 0.05) {
      const c = { u, t: 100 + u, seed, desk: 1 };
      const count = new Hands();
      const f = { ...frame(seed, count, r.keyHands, ACTIVITY_OF[mode]), t: c.t, since: u };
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
