import { describe, expect, it, vi } from "vitest";
import { ROUTINES } from "../src/components/gems/gem-routines";

describe("Wall Push (#2415)", () => {
  it.each([24, 96, 180])("keeps the wall invisible at gem size %i while retaining sweat", (size) => {
    const lineTo = vi.fn();
    const arc = vi.fn();
    const ctx = new Proxy({ globalAlpha: 1, lineTo, arc } as Record<string | symbol, unknown>, {
      get: (target, key) => key in target ? target[key] : () => undefined,
      set: (target, key, value) => ((target[key] = value), true),
    });
    const routine = ROUTINES.stuck.find((item) => item.id === "wall-push")!;
    for (const u of [0, 0.4, 1, 2.4, 10]) {
      routine.fx!({ ctx, box: { x: 10, y: 20, s: size } } as never, { t: u, u, seed: 0 });
    }
    expect(lineTo).not.toHaveBeenCalled();
    if (size >= 40) expect(arc).toHaveBeenCalled();
    else expect(arc).not.toHaveBeenCalled();
  });
});
