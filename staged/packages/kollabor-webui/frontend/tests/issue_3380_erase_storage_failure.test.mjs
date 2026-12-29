// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { erasePhoneData } from "../src/phonelink/erase";

beforeEach(() => {
  vi.stubGlobal("location", { reload: vi.fn() });
  sessionStorage.setItem("kollab.phonelink.pending.v1", "saved");
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("Unpair This Phone when one storage area is denied (#3380)", () => {
  it("still clears session storage when local storage cannot be cleared", async () => {
    const clear = Storage.prototype.clear;
    vi.spyOn(Storage.prototype, "clear").mockImplementation(function () {
      if (this === localStorage) throw new Error("local storage denied");
      clear.call(this);
    });

    await expect(erasePhoneData(false)).rejects.toThrow("could not erase");
    expect(Object.keys(sessionStorage)).toEqual([]);
  });
});
