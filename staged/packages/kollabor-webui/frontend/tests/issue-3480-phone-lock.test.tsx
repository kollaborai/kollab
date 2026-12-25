// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneAppSecurityBoundary } from "@/phonelink/BiometricLock";
import { setAuthenticatorForTests } from "@/phonelink/biometric";

describe("phone app lock after leaving while locked (#3480)", () => {
  let host: HTMLElement;
  let root: Root;
  let visibility: DocumentVisibilityState;
  const render = async () => {
    await act(async () => root.render(<PhoneAppSecurityBoundary>private chat</PhoneAppSecurityBoundary>));
  };
  const changeVisibility = async (next: DocumentVisibilityState) => {
    visibility = next;
    await act(async () => document.dispatchEvent(new Event("visibilitychange")));
  };

  beforeEach(() => {
    vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-12T12:00:00Z"));
    localStorage.clear();
    visibility = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
    history.replaceState(null, "", "/index.html");
    host = document.body.appendChild(document.createElement("div"));
    root = createRoot(host);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    setAuthenticatorForTests(null);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("reveals the lock screen after another background and return", async () => {
    await render();
    await changeVisibility("hidden");
    vi.advanceTimersByTime(5 * 60 * 1000);
    await changeVisibility("visible");
    expect(host.textContent).toContain("Kollab is locked.");
    await changeVisibility("hidden");
    expect(document.documentElement.getAttribute("data-biometric-cover")).toBe("snapshot");
    await changeVisibility("visible");
    expect(host.textContent).toContain("Unlock");
    expect(document.documentElement.hasAttribute("data-biometric-cover")).toBe(false);
  });

  it("still requires authentication after restarting while locked", async () => {
    await render();
    await changeVisibility("hidden");
    vi.advanceTimersByTime(5 * 60 * 1000);
    await changeVisibility("visible");
    expect(host.textContent).toContain("Kollab is locked.");
    await act(async () => root.unmount());
    root = createRoot(host);
    await render();
    expect(host.textContent).toContain("Kollab is locked.");
  });

  it("keeps short returns and restarts unlocked", async () => {
    await render();
    await changeVisibility("hidden");
    vi.advanceTimersByTime(4 * 60 * 1000);
    await changeVisibility("visible");
    expect(host.textContent).not.toContain("Kollab is locked.");
    await act(async () => root.unmount());
    root = createRoot(host);
    await render();
    expect(host.textContent).not.toContain("Kollab is locked.");
  });

  it("clears the lock after successful authentication, including on restart", async () => {
    const authenticate = vi.fn(async () => {});
    setAuthenticatorForTests({ checkStatus: async () => ({ isAvailable: true, biometryType: 2 }), authenticate });
    await render();
    await changeVisibility("hidden");
    vi.advanceTimersByTime(5 * 60 * 1000);
    await changeVisibility("visible");
    const button = host.querySelector("button");
    expect(button).not.toBeNull();
    await act(async () => button!.click());
    expect(authenticate).toHaveBeenCalledOnce();
    expect(host.textContent).not.toContain("Kollab is locked.");
    await act(async () => root.unmount());
    root = createRoot(host);
    await render();
    expect(host.textContent).not.toContain("Kollab is locked.");
  });
});
