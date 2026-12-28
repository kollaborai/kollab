// @vitest-environment jsdom
// The store app runs at /index.html, not at PhoneLink's address. It is still the phone app (#3334).
import { afterEach, describe, expect, it } from "vitest";
import { isBiometricApprovalRequired, requireUnlock, setAuthenticatorForTests } from "@/phonelink/biometric";
import { inPhoneApp, pagePath } from "@/utils/page-route";

const refuseWith = (code?: string) =>
  setAuthenticatorForTests({
    checkStatus: async () => ({ isAvailable: false, biometryType: 2 }),
    // The native plugin rejects with a plain object, and leaves `code` out when it has none.
    authenticate: () => Promise.reject({ message: "Refused.", ...(code ? { code } : {}) }),
  });

afterEach(() => setAuthenticatorForTests(null));

describe("the store app at its own address", () => {
  it("is the phone app", () => {
    expect(inPhoneApp("/index.html", true)).toBe(true);
    expect(inPhoneApp("/index.html", false)).toBe(false);
  });

  it("keeps its own page addresses, because it has no /relay/v1/phone pages", () => {
    expect(pagePath("/learn", "/index.html")).toBe("/learn");
  });

  it("asks for Face ID before a command is approved, until the person turns that off", () => {
    window.history.replaceState(null, "", "/index.html");
    expect(isBiometricApprovalRequired({ requireAppUnlock: true, requireCommandApproval: true }, true)).toBe(true);
    expect(isBiometricApprovalRequired({ requireAppUnlock: true, requireCommandApproval: false }, true)).toBe(false);
    expect(isBiometricApprovalRequired({ requireAppUnlock: true, requireCommandApproval: true }, false)).toBe(false);
  });
});

describe("the Face ID lock", () => {
  it("lets in the owner of a phone without a passcode, because there is nothing to check", async () => {
    refuseWith("passcodeNotSet");
    await expect(requireUnlock("Unlock Kollab")).resolves.toBeUndefined();
  });

  it.each(["userCancel", "authenticationFailed", "biometryLockout", "biometryNotEnrolled", undefined])(
    "stays locked when the phone answers %s",
    async (code) => {
      refuseWith(code);
      await expect(requireUnlock("Unlock Kollab")).rejects.toMatchObject({ message: "Refused." });
    },
  );
});
