// Clean-room review round 2, on 882c47974.
import { describe, expect, it } from "vitest";
import hamburger from "../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";
import { drawGemCrownPart, type GemCrownPart } from "@/components/gems/gem-parts";

// Like a real 2D canvas: a gradient with a non-finite number throws; other calls just record.
function canvas() {
  const fills: string[] = [];
  const ctx = new Proxy({} as Record<string, unknown>, {
    get: (_target, key) => {
      if (key === "fillStyle") return fills.at(-1);
      if (key === "createRadialGradient") {
        return (...args: number[]) => {
          if (!args.every(Number.isFinite)) throw new TypeError("The provided double value is non-finite.");
          return { addColorStop() {} };
        };
      }
      return () => {};
    },
    set: (_target, key, value) => {
      if (key === "fillStyle") fills.push(String(value));
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
  return { ctx, fills };
}

describe("an installed hat whose fit overflows", () => {
  it("is left off rather than stopping the gem's frame", () => {
    // A band of 5e-324 is above zero, so the catalog takes it, but the band-to-head scale overflows to Infinity.
    const { ctx, fills } = canvas();
    const fit = { x: 10, y: 10, angle: 0, squash: 1, k: Infinity } as Parameters<typeof drawGemCrownPart>[3];
    expect(() => drawGemCrownPart(ctx, hamburger as GemCrownPart, "idle", fit)).not.toThrow();
    expect(fills).toEqual([]);
  });

  it("is still drawn when its fit is finite", () => {
    const { ctx, fills } = canvas();
    const fit = { x: 10, y: 10, angle: 0, squash: 1, k: 20 } as Parameters<typeof drawGemCrownPart>[3];
    drawGemCrownPart(ctx, hamburger as GemCrownPart, "idle", fit);
    expect(fills.length).toBeGreaterThan(0);
  });
});
