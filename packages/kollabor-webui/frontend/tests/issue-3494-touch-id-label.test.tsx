// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BiometricSettingsPanel } from "@/components/panels/BiometricSettings";
import { biometricLabel, biometricLabelFromStatus, requireApprovalAuthentication, setAuthenticatorForTests } from "@/phonelink/biometric";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ANDROID = "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36";

/** Type 1 is Touch ID or an Android fingerprint, 2 Face ID or an Android face, 0 none. The person cancels every question. */
function phoneWith(biometryType: number) {
  setAuthenticatorForTests({
    checkStatus: async () => ({ isAvailable: biometryType > 0, biometryType }),
    authenticate: () => Promise.reject(new Error("userCancel")),
  });
}

afterEach(() => {
  setAuthenticatorForTests(null);
  vi.restoreAllMocks();
  document.body.replaceChildren();
});

describe("the name of the unlock method (#3494)", () => {
  it.each([[1, "Touch ID"], [2, "Face ID"], [0, "Face ID"]])("type %i on an iPhone is %s", async (type, label) => {
    phoneWith(type);
    expect(biometricLabelFromStatus({ isAvailable: type > 0, biometryType: type })).toBe(label);
    expect(await biometricLabel()).toBe(label);
    await expect(requireApprovalAuthentication(true)).rejects.toThrow(`Approval needs ${label}.`);
  });

  it.each([0, 1, 2, 3])("type %i on Android is Fingerprint", (type) => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue(ANDROID);
    expect(biometricLabelFromStatus({ isAvailable: type > 0, biometryType: type })).toBe("Fingerprint");
  });

  it("is Face ID on an iPhone that does not answer", async () => {
    setAuthenticatorForTests({ checkStatus: () => Promise.reject(new Error("no answer")), authenticate: async () => {} });
    expect(await biometricLabel()).toBe("Face ID");
  });

  it("is the one in Settings", async () => {
    phoneWith(1);
    const host = document.body.appendChild(document.createElement("div"));
    const root = createRoot(host);
    await act(async () => root.render(<BiometricSettingsPanel />));
    expect(host.textContent).toContain("Require Touch ID");
    expect(host.textContent).toContain("Require Touch ID to Approve Commands");
    expect(host.querySelector('[role="switch"]')?.getAttribute("aria-label")).toBe("Require Touch ID");
    await act(async () => root.unmount());
  });
});
