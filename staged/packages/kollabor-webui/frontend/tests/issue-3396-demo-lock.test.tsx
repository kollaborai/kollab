// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneAppSecurityBoundary } from "@/phonelink/BiometricLock";
import { APP_HIDDEN_AT_KEY } from "@/phonelink/biometric";

const tenMinutesAgo = () => String(Date.now() - 10 * 60 * 1000);

describe("the store app's demo has no app lock (#3396)", () => {
  let root: Root;
  const host = document.body; // the lock lies next to the app

  beforeEach(() => {
    vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    localStorage.clear();
    root = createRoot(host.appendChild(document.createElement("div")));
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    host.replaceChildren();
    history.replaceState(null, "", "/");
    vi.unstubAllGlobals();
  });

  const open = async (address: string) => {
    history.replaceState(null, "", address);
    await act(async () => root.render(<PhoneAppSecurityBoundary>the app</PhoneAppSecurityBoundary>));
    return host.textContent;
  };

  it("opens the demo after a long absence without asking for Face ID", async () => {
    localStorage.setItem(APP_HIDDEN_AT_KEY, tenMinutesAgo());
    expect(await open("/index.html?demo=1")).toBe("the app");
  });

  it("does not note when the demo was left, so a computer paired after it opens unlocked", async () => {
    await open("/index.html?demo=1");
    await act(async () => window.dispatchEvent(new Event("pagehide")));
    expect(localStorage.getItem(APP_HIDDEN_AT_KEY)).toBeNull();
  });

  it("still locks a paired computer after a long absence", async () => {
    localStorage.setItem(APP_HIDDEN_AT_KEY, tenMinutesAgo());
    expect(await open("/index.html")).toContain("Kollab is locked.");
  });
});
