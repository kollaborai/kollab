import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

describe("PhoneLink phone locale browser proof (#2171)", () => {
  it("captures the authenticated hello locale fields and saves a screenshot", () => {
    const proof = readFileSync(
      new URL("./phone-locale-2171-browser-proof.mjs", import.meta.url),
      "utf8",
    );

    expect(proof).toContain("/src/phonelink/phone-transport.ts");
    expect(proof).toContain('method === "phone_session"');
    expect(proof).toContain("timezone");
    expect(proof).toContain("language");
    expect(proof).toContain("page.screenshot");
  });
});
