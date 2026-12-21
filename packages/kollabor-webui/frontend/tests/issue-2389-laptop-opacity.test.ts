import { describe, expect, it } from "vitest";
import { drawProps } from "../src/components/gems/gem-props";

describe("Super Mode laptop opacity (#2389)", () => {
  it.each([-1, 1])("keeps the original laptop on side %s solid through entry, turns and exit", (original) => {
    const drawn: { side: number; alpha: number }[] = [];
    let depth = 0;
    let side = 1;
    const ctx = new Proxy({ globalAlpha: 1 } as Record<string, unknown>, {
      get(target, key: string) {
        if (key === "save") return () => { depth += 1; if (depth === 1) side = 1; };
        if (key === "restore") return () => { depth -= 1; };
        if (key === "scale") return (x: number) => { if (depth === 1 && x === -1) side = -1; };
        return key in target ? target[key] : () => ({ addColorStop() {} });
      },
      set(target, key: string, value) {
        if (key === "globalAlpha" && depth === 1) drawn.push({ side, alpha: value as number });
        target[key] = value;
        return true;
      },
    });
    for (const [dual, facing] of [[0, original], [0.2, original], [0.2, -original], [1, -original], [0.2, -original], [0.021, -original], [0.019, original], [0, original]]) {
      drawn.length = 0;
      drawProps({ ctx, t: 5, since: 2, seed: 1, box: { x: 0, y: 0, s: 120 }, rgb: [120, 80, 200], desk: 1, deskSide: facing, laptopSide: original, dual, activity: "thinking", still: false } as never);
      expect(drawn, `dual=${dual} facing=${facing}`).toEqual(dual < 0.02
        ? [{ side: original, alpha: 1 }]
        : [{ side: 1, alpha: original === 1 ? 1 : Math.min(1, dual * 1.5) }, { side: -1, alpha: original === -1 ? 1 : Math.min(1, dual * 1.5) }]);
    }
  });
});
