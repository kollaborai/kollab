import { describe, expect, it } from "vitest";
import { refuse } from "../scripts/store-art/check-text.mjs";
import { BANNER, PICTURES } from "../scripts/store-art/pictures.mjs";

describe("store pictures (#3347)", () => {
  it.each(["Demo — pair your computer", "Try the demo", "/Users/someone/site", "/home/someone", "saved by sam", "on SAMS-MAC"])(
    "refuses a screen that says %s",
    (text) => expect(() => refuse(`Koordinator\n${text}\nSession`, ["sam", "sams-mac"])).toThrow("A store picture would show"),
  );

  it("lets the bakery through", () => {
    expect(() => refuse("sites/crumb bash\nThe same page on a laptop", ["sam", "sams-mac"])).not.toThrow();
  });

  it("has a clean headline and its own screen for every picture", () => {
    for (const { headline } of [...PICTURES, BANNER]) {
      expect(() => refuse(headline.join(" "))).not.toThrow();
      expect(headline.join(" ")).not.toMatch(/[,.!]/);
    }
    expect(new Set(PICTURES.map((picture) => picture.photo)).size).toBe(PICTURES.length);
    expect(PICTURES.map((picture) => picture.photo)).toContain(BANNER.photo);
  });
});
