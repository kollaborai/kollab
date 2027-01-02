import { describe, expect, it } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

/** How strongly a color stands out on a page of that brightness (0 black, 1 white), as WCAG measures it. */
function contrast(color: string, page: 0 | 1) {
  const [r, g, b] = color.match(/\d+/g)!.map((v) => {
    const c = Number(v) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return page ? 1.05 / (light + 0.05) : (light + 0.05) / 0.05;
}

describe("Mic Feedback squeal (#2419)", () => {
  it("draws a yellow zigzag for a dark page over a wider dark one for a white page, and both come and go together", () => {
    const strokes: { color: string; width: number; alpha: number }[] = [];
    const ctx = {
      strokeStyle: "", lineWidth: 0, globalAlpha: 1, kept: [] as number[],
      save() { this.kept.push(this.globalAlpha); }, restore() { this.globalAlpha = this.kept.pop()!; },
      beginPath() {}, moveTo() {}, lineTo() {},
      stroke() { strokes.push({ color: this.strokeStyle, width: this.lineWidth, alpha: this.globalAlpha }); },
    };
    const routine = ROUTINES.talking.find((r) => r.id === "feedback")!;
    for (const u of [2.2, 2.6]) routine.fx!({ ctx, box: { x: 0, y: 0, s: 100 } } as never, { u, t: u, seed: 0, desk: 0 });
    expect(strokes).toHaveLength(4);
    const [edge, line] = strokes.slice(2);
    expect(contrast(edge.color, 1)).toBeGreaterThanOrEqual(3);
    expect(contrast(line.color, 0)).toBeGreaterThanOrEqual(3);
    expect(edge.width).toBeGreaterThan(line.width);
    expect(edge.alpha).toBe(line.alpha);
    expect(line.alpha).toBeGreaterThan(strokes[1].alpha);
    expect(ctx.globalAlpha).toBe(1);
  });
});
