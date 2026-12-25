import { describe, expect, it, vi } from "vitest";
import { gemEngine } from "../src/components/gems/gem-engine";
import { drawKeyHands, drawProps } from "../src/components/gems/gem-props";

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
      // The hands on the keys are the gem's own: solid at whichever laptop it faces, also at one that fades.
      drawn.length = 0;
      const hands: { side: number; alpha: unknown }[] = [];
      const at = new Proxy(ctx, { get: (target, key: string) => key === "ellipse" ? () => hands.push({ side, alpha: target.globalAlpha }) : target[key] });
      drawKeyHands({ ctx: at, t: 5, since: 2, seed: 1, box: { x: 0, y: 0, s: 120 }, rgb: [120, 80, 200], desk: 1, deskSide: facing, laptopSide: original, dual, activity: "typing", still: false } as never);
      expect(hands.length, `hands at dual=${dual}`).toBeGreaterThan(0);
      for (const hand of hands) expect(hand, `dual=${dual} facing=${facing}`).toEqual({ side: facing, alpha: 1 });
    }
  });

  it("keeps its side when the gem sits down again before the laptops are gone", () => {
    const random = vi.spyOn(Math, "random").mockReturnValue(0.9); // picks the left side
    const sidesAt = [0.5, 0.09, 0.03, 0.01].map((desk) => {
      const avatar = { activity: "idle", prev: "idle", busySince: 0, danceAt: 0, desk, dual: 0.13, side: 0.4, sideGoal: 1, moves: {}, carry: {} };
      (gemEngine as any).changeActivity(avatar, "typing", 100);
      return avatar.sideGoal;
    });
    random.mockRestore();
    expect(sidesAt).toEqual([1, 1, 1, -1]); // at 0.01 no laptop is drawn any more
  });
});
