import { describe, expect, it, vi } from "vitest";
import { phoneLocaleHello } from "../src/phonelink/phone-transport";

describe("PhoneLink phone locale hello (#2171)", () => {
  it("sends the phone's IANA time zone and preferred language", () => {
    vi.stubGlobal("Intl", {
      DateTimeFormat: () => ({ resolvedOptions: () => ({ timeZone: "Asia/Tokyo" }) }),
    });
    vi.stubGlobal("navigator", { language: "ja-JP" });

    expect(phoneLocaleHello()).toEqual({ timezone: "Asia/Tokyo", language: "ja-JP" });

    vi.unstubAllGlobals();
  });
});
