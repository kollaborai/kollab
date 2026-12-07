import { describe, expect, it } from "vitest";
import { autoHat, HAT_STYLES, seasonFor, type Season } from "../src/components/gems/gem-face";

const cases: [string, Season][] = [
  ["2026-01-01", "newyear"], ["2026-01-02", "none"], ["2026-01-31", "none"],
  ["2026-02-01", "valentines"], ["2026-02-14", "valentines"], ["2026-02-15", "none"],
  ["2026-02-28", "none"], ["2026-03-01", "stpatricks"], ["2026-03-17", "stpatricks"], ["2026-03-18", "none"],
  ["2008-03-16", "stpatricks"], ["2008-03-17", "stpatricks"], ["2008-03-18", "easter"],
  ["2027-03-20", "none"], ["2027-03-21", "easter"], ["2027-03-28", "easter"], ["2027-03-29", "easter"], ["2027-03-30", "none"],
  ["2026-06-26", "none"], ["2026-06-27", "july4"], ["2026-07-04", "july4"], ["2026-07-05", "none"],
  ["2026-09-30", "none"], ["2026-10-01", "halloween"], ["2026-10-31", "halloween"],
  ["2026-11-01", "thanksgiving"], ["2026-11-26", "thanksgiving"], ["2026-11-27", "none"],
  ["2026-11-30", "none"], ["2026-12-01", "xmas"], ["2026-12-30", "xmas"], ["2026-12-31", "newyear"], ["2027-01-01", "newyear"], ["2027-01-02", "none"],
];
describe("holiday seasons", () => {
  it.each(cases)("%s is %s", (iso, expected) => {
    const [y, m, d] = iso.split("-").map(Number);
    expect(seasonFor(new Date(y, m - 1, d))).toBe(expected);
  });
  it.each([
    ["valentines", "Valentine's Day"], ["stpatricks", "St. Patrick's Day"], ["easter", "Easter"],
    ["july4", "Fourth of July"], ["thanksgiving", "Thanksgiving"], ["newyear", "New Year"],
    ["halloween", "Halloween"], ["xmas", "Christmas"],
  ] as [Season, string][])("auto hats belong to %s", (season, group) => {
    for (let i = 0; i < 50; i++) {
      const id = autoHat("engineering", season, i * Math.PI * 2 / 50);
      expect(HAT_STYLES.find((hat) => hat.id === id)?.group).toBe(group);
    }
  });
});
