import { expect, test } from "vitest";
import { MASCOT_MAX_SCALE, wheelSize } from "@/components/agents/use-wheel-size";

test("scrolling up over a mascot grows it, scrolling down shrinks it back", () => {
  const grown = wheelSize(56, -100, 56);
  expect(grown).toBeGreaterThan(56);
  expect(wheelSize(grown, 100, 56)).toBeCloseTo(56, 5);
});

test("a mascot never shrinks below its own size or grows past the cap", () => {
  expect(wheelSize(56, 400, 56)).toBe(56);
  expect(wheelSize(56, -100_000, 56)).toBe(56 * MASCOT_MAX_SCALE);
});

test("a spot can set a lower cap, as the sidebar rows do", () => {
  expect(wheelSize(40, -100_000, 40, 2)).toBe(80);
});

test("small trackpad steps add up instead of rounding away", () => {
  let size = 112;
  for (let i = 0; i < 40; i++) size = wheelSize(size, -2, 112);
  expect(size).toBeGreaterThan(112 * 1.1);
});
