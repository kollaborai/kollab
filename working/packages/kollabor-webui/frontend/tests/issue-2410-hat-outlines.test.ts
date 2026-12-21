import { describe, expect, it } from "vitest";
import { drawHat } from "../src/components/gems/gem-hats";

// Capture paths stroked by the public renderer.
function render(hat: string, still = true, t = 0) {
  let path: string[] = [];
  const strokes: { path: string[]; color: string }[] = [];
  const state: Record<string, unknown> = {};
  const gradient = { addColorStop() {} };
  const ctx = new Proxy(state, {
    get(target, key: string) {
      if (key === "beginPath") return () => { path = []; };
      if (["ellipse", "arc", "moveTo", "lineTo", "quadraticCurveTo", "bezierCurveTo", "roundRect"].includes(key)) {
        return (...args: number[]) => { path.push(`${key}:${args.slice(0, 4).map((n) => n.toFixed(2)).join(",")}`); };
      }
      if (key === "stroke") return () => strokes.push({ path: [...path], color: String(target.strokeStyle) });
      if (key.startsWith("create") && key.endsWith("Gradient")) return () => gradient;
      return target[key] ?? (() => {});
    },
    set(target, key: string, value) { target[key] = value; return true; },
  }) as unknown as CanvasRenderingContext2D;
  drawHat({ ctx, hat, rgb: [120, 80, 200], still, t, seed: 0 } as never, { x: 0, y: 0, k: 100, angle: 0, squash: 1 } as never);
  return strokes;
}

const hasPath = (hat: string, part: string, count = 1, still = true, t = 0) =>
  render(hat, still, t).filter((s) => s.path.some((p) => p.startsWith(part)) && s.color !== "undefined").length >= count;

describe("pale hat outlines on white (#2410)", () => {
  it("outlines both ears, each tiara jewel, and every crown ray", () => {
    expect(hasPath("bunny", "ellipse:0.00,0.00,5.50,16.00", 2)).toBe(true);
    expect(hasPath("tiara", "arc:", 3)).toBe(true);
    expect(hasPath("liberty", "lineTo:0.00,-25.00", 7)).toBe(true);
  });
  it("outlines the sailor cap and the visible chef lobes", () => {
    expect(hasPath("sailor", "lineTo:-14.00,-15.00")).toBe(true);
    expect(hasPath("chef", "arc:", 3)).toBe(true);
  });
  it("outlines both moving propeller blades and the Santa trim", () => {
    for (const t of [0, Math.PI / 18]) expect(hasPath("propeller", "ellipse:", 3, false, t)).toBe(true);
    expect(hasPath("santa", "arc:", 11)).toBe(true);
  });
});
