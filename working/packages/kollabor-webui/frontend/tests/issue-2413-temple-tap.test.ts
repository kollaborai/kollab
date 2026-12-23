import { describe, expect, it } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

describe("Temple Tap's thinking label (#2413)", () => {
  it("draws legible text away from the hat at the smallest and larger gem sizes", () => {
    const routine = ROUTINES.thinking.find((r) => r.id === "temple-tap")!;
    for (const s of [40, 80, 160]) {
      const ink: { font?: string; x?: number; y?: number; alpha?: number } = {};
      const ctx = {
        globalAlpha: 1, font: "", save() {}, restore() {}, strokeText() {},
        fillText(_text: string, x: number, y: number) {
          Object.assign(ink, { font: this.font, x, y, alpha: this.globalAlpha });
        },
      };
      routine.fx!({ ctx, box: { x: 0, y: 0, s } } as never, { u: 1, t: 1, seed: 0, desk: 0 });
      expect(Number(ink.font!.match(/(\d+)px/)![1]), `font at size ${s}`).toBeGreaterThanOrEqual(12);
      expect(ink.alpha).toBeGreaterThanOrEqual(0.9);
      expect(ink.y! / s, `label clears the Santa pompom at size ${s}`).toBeGreaterThanOrEqual(0.42);
    }
  });
});
