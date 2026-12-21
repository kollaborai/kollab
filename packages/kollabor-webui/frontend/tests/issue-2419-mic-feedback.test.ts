import { describe, expect, it } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

function luminance(rgb: number[]) {
  const linear = rgb.map((v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

describe("Mic Feedback squeal (#2419)", () => {
  it("draws a zigzag distinguishable from both white and black at its peak", () => {
    const strokes: string[] = [];
    const ctx = {
      strokeStyle: "",
      lineWidth: 0,
      beginPath() {}, moveTo() {}, lineTo() {},
      stroke() { strokes.push(this.strokeStyle); },
    };
    const routine = ROUTINES.talking.find((r) => r.id === "feedback")!;
    routine.fx!({ ctx, box: { x: 0, y: 0, s: 100 } } as never, { u: 2.6, t: 2.6, seed: 0, desk: 0 });
    expect(strokes.length).toBeGreaterThan(0);
    const color = strokes[0].match(/rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)/);
    expect(color).not.toBeNull();
    const light = luminance(color!.slice(1).map(Number));
    expect(1.05 / (light + 0.05)).toBeGreaterThanOrEqual(3);
    expect((light + 0.05) / 0.05).toBeGreaterThanOrEqual(3);
  });
});
