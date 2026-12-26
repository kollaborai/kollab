// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneAppSecurityBoundary } from "@/phonelink/BiometricLock";
import { APP_HIDDEN_AT_KEY, setAuthenticatorForTests } from "@/phonelink/biometric";

describe("leaving the locked phone app without unlocking it (#3480)", () => {
  let root: Root;
  const host = document.body; // the lock lies next to the app

  const openApp = async () => {
    root = createRoot(host.appendChild(document.createElement("div")));
    await act(async () => root.render(<PhoneAppSecurityBoundary>the app</PhoneAppSecurityBoundary>));
  };
  const closeApp = () => act(async () => root.unmount());
  const turn = (state: "hidden" | "visible") => act(async () => {
    vi.spyOn(document, "visibilityState", "get").mockReturnValue(state);
    document.dispatchEvent(new Event("visibilitychange"));
  });
  const unlock = async () => {
    setAuthenticatorForTests({
      checkStatus: async () => ({ isAvailable: true, biometryType: 2 }),
      authenticate: async () => {},
    });
    await act(async () => host.querySelector("button")!.click());
    expect(host.textContent).toBe("the app");
  };
  const covered = () => document.documentElement.dataset.biometricCover === "snapshot";

  beforeEach(async () => {
    vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.useFakeTimers({ toFake: ["Date"] });
    localStorage.setItem(APP_HIDDEN_AT_KEY, String(Date.now() - 10 * 60 * 1000));
    await openApp();
    expect(host.textContent).toContain("Kollab is locked.");
    expect(covered()).toBe(false);
  });
  afterEach(async () => {
    await closeApp();
    host.replaceChildren();
    localStorage.clear();
    setAuthenticatorForTests(null);
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("comes back to the lock screen, not to an empty one", async () => {
    await turn("hidden");
    expect(covered()).toBe(true); // the app switcher shows no chat
    await turn("visible");
    await act(async () => window.dispatchEvent(new Event("focus")));
    expect(host.textContent).toContain("Kollab is locked.");
    expect(covered()).toBe(false);
  });

  it("stays locked when it is closed and opened again", async () => {
    await closeApp();
    await openApp();
    expect(host.textContent).toContain("Kollab is locked.");

    await turn("hidden");
    await turn("visible");
    await turn("hidden");
    await closeApp();
    await turn("visible");
    await openApp();
    expect(host.textContent).toContain("Kollab is locked.");
  });

  it("stays open after Face ID, also when it is closed and opened again", async () => {
    await unlock();
    await closeApp();
    await openApp();
    expect(host.textContent).toBe("the app");
  });

  it.each([[4, "the app"], [6, "Kollab is locked."]])("after %i minutes away it shows: %s", async (minutes, text) => {
    await unlock();
    await turn("hidden");
    expect(covered()).toBe(true);
    vi.setSystemTime(Date.now() + minutes * 60 * 1000);
    await turn("visible");
    expect(host.textContent).toContain(text);
    expect(host.textContent!.includes("Kollab is locked.")).toBe(minutes === 6);
    expect(covered()).toBe(false);
  });
});
