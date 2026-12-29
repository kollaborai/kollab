import { describe, expect, it } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

function rings(size: number, u: number) {
  const strokes: { color: unknown; alpha: number; width: number }[] = [];
  let arc = false;
  const ctx = new Proxy({ globalAlpha: 1 } as Record<string, any>, {
    get(target, key: string) {
      if (key in target) return target[key];
      if (key === "beginPath") return () => { arc = false; };
      if (key === "arc") return () => { arc = true; };
      if (key === "stroke") return () => { if (arc) strokes.push({ color: target.strokeStyle, alpha: target.globalAlpha, width: target.lineWidth }); };
      return () => ({ addColorStop() {} });
    },
  });
  const routine = ROUTINES.talking.find((r) => r.id === "megaphone")!;
  routine.held!({ ctx, box: { x: 0, y: 0, s: size }, rgb: [120, 80, 200], hands: { drawn: 0 } } as never, { u, t: u, seed: 0, desk: 0 });
  return strokes;
}

describe("megaphone sound rings (#2418)", () => {
  it("draws pulsing light rings with a dark edge for both page colors", () => {
    const strokes = rings(100, 1);
    expect(strokes).toHaveLength(6);
    for (let i = 0; i < strokes.length; i += 2) {
      expect(strokes[i].color).toBe("rgba(40,44,60,0.75)");
      expect(strokes[i + 1].color).toBe("white");
      expect(strokes[i].width).toBeGreaterThan(strokes[i + 1].width);
      expect(strokes[i].alpha).toBeCloseTo(strokes[i + 1].alpha);
    }
    expect(new Set(strokes.filter((_, i) => i % 2 === 0).map((s) => s.alpha)).size).toBeGreaterThan(1);
  });

  it("omits the rings for small gems", () => {
    expect(rings(39, 1)).toHaveLength(0);
  });
});
