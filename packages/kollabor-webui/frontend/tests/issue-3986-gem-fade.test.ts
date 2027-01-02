// Every gem routine follows a fade that is set around it, and looks as before without one (#3986).
import { describe, expect, it } from "vitest";
import { EYE_STYLES, HAT_STYLES, SEASONS, type FaceFrame } from "../src/components/gems/gem-face";
import { ACTIVITY_OF, ROUTINES, ROUTINE_MODES } from "../src/components/gems/gem-routines";

const DRAWS = new Set(["fill", "stroke", "fillRect", "strokeRect", "fillText", "strokeText", "drawImage"]);

/** A canvas that draws nothing and writes down the strength of every drawing call. It keeps `globalAlpha` as a real one does. */
function canvas(strength: number, seen: number[]) {
  const stub = { addColorStop() {}, width: 10 };
  const saved: number[] = [];
  let alpha = strength;
  return new Proxy({ lineWidth: 1, font: "10px sans-serif" } as Record<string | symbol, unknown>, {
    get: (s, k) => {
      if (k === "globalAlpha") return alpha;
      if (k === "save") return () => void saved.push(alpha);
      if (k === "restore") return () => void (alpha = saved.pop() ?? alpha);
      if (DRAWS.has(String(k))) return () => void seen.push(alpha);
      return k in s ? s[k] : () => stub;
    },
    set: (s, k, v) => {
      if (k !== "globalAlpha") s[k] = v;
      else if (v >= 0 && v <= 1) alpha = v; // a real canvas ignores every other value
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
}

/** The strength of every drawing call of a routine in 20 seconds, on a gem of each size and with its laptop half and fully there. */
function strengths(mode: (typeof ROUTINE_MODES)[number], index: number, strength: number) {
  const r = ROUTINES[mode][index];
  const seen: number[] = [];
  for (const [s, desk, seed] of [[120, 1, 0.4], [64, 0.5, 2.1], [32, 1, 4.7]]) {
    for (let u = 0; u <= 20; u += 0.05) {
      const c = { u, t: 100 + u, seed, desk };
      const frame = (): FaceFrame => ({
        ctx: canvas(strength, seen), t: c.t, since: u, prev: "idle", box: { x: 20, y: 20, s },
        anchor: { x: 0.5, y: 0.5, gap: 1.15, view: { x0: -0.2, x1: 1.2, y0: -0.3, y1: 1.1 } },
        shift: { x: 0, y: 0 }, look: { x: 0, y: 0 }, blink: 0, activity: ACTIVITY_OF[mode], style: EYE_STYLES[0].id, hat: HAT_STYLES[0].id,
        season: SEASONS[0].id, rgb: [120, 190, 33], dark: true, talk: 0.5, desk, atDesk: true, bubble: 1, big: s >= 96, seed, still: false,
        lid: 0, mouthOpen: 0.5, leave: 0, deskSide: 1, laptopSide: 1, dual: 0, hands: { drawn: 0 }, keyHands: r.keyHands,
      });
      r.held?.(frame(), c);
      r.fx?.(frame(), c);
    }
  }
  return seen;
}
const all = ROUTINE_MODES.flatMap((mode) => ROUTINES[mode].map((r, index) => ({ name: `${mode}/${r.id}`, mode, index })));

/** The routines that set a strength of their own before #3986: how often each one draws here, and the sum of its strengths. */
const BEFORE: [name: string, calls: number, sum: number][] = [
  ["resting/coffee-sip", 10000, 9122.2003],
  ["thinking/idea-orbit", 3872, 2559.8003],
  ["busy/speed-demon", 7130, 3804.3791],
  ["busy/coffee-and-code", 9560, 9069.9490],
  ["reading/speed-reader", 7200, 3246.7312],
  ["talking/storyteller", 8000, 5322.1849],
  ["done/confetti", 1913, 1682.5101],
  ["done/fist-pump", 452, 446.8528],
  ["done/trophy", 828, 711.4806],
  ["dreaming/sleep-mumble", 2400, 1487.1716],
  ["dreaming/levitate", 4400, 3355.7220],
  ["dreaming/moon-rock", 8400, 6023.2057],
  ["dreaming/sleep-talk", 3456, 2824.2989],
];

describe("gem routines under a fade (#3986)", () => {
  it("draws every routine at half its strength when half is set around it", () => {
    const wrong = all.filter(({ mode, index }) => {
      const whole = strengths(mode, index, 1);
      const half = strengths(mode, index, 0.5);
      return half.length !== whole.length || half.some((value, i) => value > 0.5 || Math.abs(value - whole[i] / 2) > 1e-9);
    });
    expect(wrong.map(({ name }) => name)).toEqual([]);
  });

  it.each(BEFORE)("draws %s as before without a fade", (name, calls, sum) => {
    const { mode, index } = all.find((routine) => routine.name === name)!;
    const whole = strengths(mode, index, 1);
    expect(whole.length).toBe(calls);
    expect(whole.reduce((total, value) => total + value, 0)).toBeCloseTo(sum, 3);
  });
});
