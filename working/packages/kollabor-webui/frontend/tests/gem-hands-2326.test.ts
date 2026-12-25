import { describe, expect, it, vi } from "vitest";

// Count every hand a routine draws: the kit's hand and rimHand are the only way a routine draws one.
const drawn = { hands: 0 };
vi.mock("../src/components/gems/routines/kit", async (load) => {
  const kit = await load<typeof import("../src/components/gems/routines/kit")>();
  return {
    ...kit,
    hand: () => void (drawn.hands += 1),
    rimHand: () => void (drawn.hands += 1),
  };
});

const { ROUTINES, ROUTINE_MODES, pickRoutine } = await import("../src/components/gems/gem-routines");

/** A canvas that takes every call and draws nothing. */
function blankCanvas() {
  const stub = { addColorStop() {}, width: 10 };
  const state: Record<string | symbol, unknown> = { globalAlpha: 1, lineWidth: 1, font: "10px sans-serif" };
  return new Proxy(state, {
    get: (s, k) => (k in s ? s[k] : () => stub),
    set: (s, k, v) => ((s[k] = v), true),
  }) as unknown as CanvasRenderingContext2D;
}

function frame(seed: number) {
  return {
    ctx: blankCanvas(),
    t: 0,
    since: 0,
    prev: "idle",
    box: { x: 0, y: 0, s: 120 },
    anchor: { x: 60, y: 60, gap: 20, view: { x0: 0, x1: 120, y0: 0, y1: 120 } },
    shift: { x: 0, y: 0 },
    look: { x: 0, y: 0 },
    blink: 1,
    activity: "idle",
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
  } as never;
}

/** Plays a routine's drawing for 20 seconds on three gems and says whether any frame drew a hand. */
function drawsHands(mode: (typeof ROUTINE_MODES)[number], index: number) {
  const r = ROUTINES[mode][index];
  drawn.hands = 0;
  for (const seed of [0.4, 2.1, 4.7]) {
    for (let u = 0; u <= 20; u += 0.05) {
      const c = { u, t: 100 + u, seed, desk: 1 };
      r.held?.(frame(seed), c);
      r.fx?.(frame(seed), c);
    }
  }
  return drawn.hands > 0;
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
  }, 30_000);

  it("with its hands full, a gem only picks routines that draw none", () => {
    for (const mode of ROUTINE_MODES) {
      for (let k = 0; k < 200; k += 1) {
        const i = pickRoutine(mode, -1, Math.random, true);
        expect(ROUTINES[mode][i].hands, `${mode}/${ROUTINES[mode][i].id}`).toBeFalsy();
      }
    }
  });
});
