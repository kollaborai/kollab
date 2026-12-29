// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// #3684: with the computer offline the phone tries again every few seconds and draws its start screen each time.
// That closed the question whether to unpair before anybody could read it.
const transport = vi.hoisted(() => ({ onState: (_state: string, _code?: string) => {} }));
vi.mock("../src/phonelink/phone-transport", () => ({
  hostFingerprint: async () => "AB CD",
  phoneIdentity: async () => ({ host: "computer" }),
  PhoneTransport: class {
    trouble = null;
    constructor(_identity: unknown, onState: typeof transport.onState) { transport.onState = onState; }
    connect() { transport.onState("connecting"); return Promise.reject(new Error("offline")); }
    installFetch() {}
    reportDiagnostic() {}
    close() {}
  },
}));
const erase = vi.hoisted(() => vi.fn(async () => {}));
vi.mock("../src/phonelink/erase", () => ({ erasePhoneData: erase, OFFLINE_UNPAIR_MESSAGE: "Erase it?" }));

const page = () => document.getElementById("kollab-phone-shell")!;
const press = (name: string) =>
  [...page().querySelectorAll("button")].find((button) => button.textContent === name)!.click();
const tryAgain = () => { transport.onState("connecting"); transport.onState("offline"); };

beforeEach(async () => {
  vi.resetModules();
  erase.mockClear();
  vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
  document.body.innerHTML = '<div id="kollab-phone-shell"></div><div id="root"></div>';
  await import("../src/phonelink/loader/main");
  await vi.waitFor(() => expect(page().textContent).toContain("Unpair This Phone"));
  press("Unpair This Phone");
  expect(page().textContent).toContain("Unpair This Phone?");
});
afterEach(() => { vi.unstubAllGlobals(); });

it("keeps the question while the phone tries to connect", () => {
  tryAgain();
  tryAgain();
  expect(page().textContent).toContain("Unpair This Phone?");
  press("Unpair This Phone");
  expect(erase).toHaveBeenCalledExactlyOnceWith(false);
});

it("goes back to the start screen, which then follows the connection again", () => {
  tryAgain();
  press("Cancel");
  expect(page().textContent).toContain("Try Again");
  expect(page().textContent).not.toContain("Unpair This Phone?");
  transport.onState("connecting");
  expect(page().textContent).toContain("Connecting");
});

it("gives way to a pairing code from the computer", () => {
  transport.onState("approval", "123 456");
  expect(page().textContent).toContain("123 456");
  expect(page().textContent).not.toContain("Unpair This Phone?");
});
