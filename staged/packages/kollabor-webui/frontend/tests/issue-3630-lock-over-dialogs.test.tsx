// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { PhoneAppSecurityBoundary } from "@/phonelink/BiometricLock";
import { APP_HIDDEN_AT_KEY, setAuthenticatorForTests } from "@/phonelink/biometric";

// What lies over what on the screen is checked by tests/phonelink-store-lock-3630-browser-proof.mjs.
let root: Root;
const show = (open: boolean) => act(async () => root.render(
  <PhoneAppSecurityBoundary>
    <Dialog open={open} onOpenChange={(next) => void show(next)}>
      <DialogContent aria-describedby={undefined}><DialogTitle>Settings</DialogTitle></DialogContent>
    </Dialog>
  </PhoneAppSecurityBoundary>,
));
const turn = (state: "hidden" | "visible") => act(async () => {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(state);
  document.dispatchEvent(new Event("visibilitychange"));
});
const unlockButton = () => [...document.querySelectorAll("button")].find((button) => button.textContent === "Unlock");
const settings = () => [...document.querySelectorAll("[role=dialog]")].find((page) => page.textContent!.includes("Settings"));

beforeEach(() => {
  vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.useFakeTimers({ toFake: ["Date"] });
  localStorage.clear();
  setAuthenticatorForTests({ checkStatus: async () => ({ isAvailable: true, biometryType: 2 }), authenticate: async () => {} });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  setAuthenticatorForTests(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each(["before", "after"])("the lock lies next to a page that opened %s it, and the page is still open after Face ID (#3630)", async (when) => {
  if (when === "after") localStorage.setItem(APP_HIDDEN_AT_KEY, String(Date.now() - 10 * 60_000));
  await show(when === "before");
  if (when === "before") {
    await turn("hidden");
    vi.setSystemTime(Date.now() + 6 * 60_000);
    await turn("visible");
  } else {
    await show(true);
  }

  const button = unlockButton()!;
  expect(button.closest("[role=dialog]")!.parentElement).toBe(document.body);
  expect(button.closest("[aria-hidden=true]")).toBeNull(); // a screen reader finds it
  expect(settings()).toBeTruthy();

  await act(async () => {
    button.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, cancelable: true }));
    button.click();
  });
  expect(unlockButton()).toBeUndefined();
  expect(settings()).toBeTruthy();
});
