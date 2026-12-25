import { describe, expect, it } from "vitest";
import { drawHat, type HatFit } from "../src/components/gems/gem-hats";
import type { FaceFrame } from "../src/components/gems/gem-face";

// Record the visible outlines drawn by the public hat renderer.
function outlines(rgb: [number, number, number], k: number) {
  const strokes: { path: string[]; color: string; width: number }[] = [];
  let path: string[] = [];
  const gradient = { addColorStop() {} };
  const state: Record<string, any> = { strokeStyle: "", lineWidth: 1 };
  const ctx = new Proxy(state, {
    get(target, key: string) {
      if (key === "beginPath") return () => { path = []; };
      if (key === "moveTo" || key === "lineTo" || key === "quadraticCurveTo") {
        return (...args: number[]) => { path.push(`${key}:${args.map((n) => (n / k).toFixed(3)).join(",")}`); };
      }
      if (key === "stroke") return () => strokes.push({ path: [...path], color: target.strokeStyle, width: target.lineWidth });
      if (key === "createLinearGradient" || key === "createRadialGradient") return () => gradient;
      return key in target ? target[key] : () => {};
    },
  }) as CanvasRenderingContext2D;
  const fit = { x: 0, y: 0, angle: 0, squash: 1, k } as HatFit;
  drawHat({ ctx, hat: "top", rgb, dark: true } as FaceFrame, fit);
  return strokes;
}

function visibleRim(stroke: { color: string; width: number }) {
  const color = /^rgba?\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)$/.exec(stroke.color);
  return color && Math.min(...color.slice(1, 4).map(Number)) >= 120 && Number(color[4]) >= 0.6 && stroke.width >= 0.6;
}

describe("Top Hat on a dark page (#2411)", () => {
  it.each([[20, 20, 20], [120, 80, 200]] as [number, number, number][])("outlines the crown and band for gem color %s", (...rgb) => {
    for (const k of [40, 200]) {
      const strokes = outlines(rgb as [number, number, number], k).filter(visibleRim);
      expect(strokes.some(({ path }) => path.includes("lineTo:-0.118,-0.270")), "crown rim").toBe(true);
      expect(strokes.some(({ path }) => path.includes("moveTo:-0.124,-0.070")), "band rim").toBe(true);
    }
  });
});
