// @vitest-environment jsdom
// The Android back button on the phone app's first screens goes one screen back (#3401).
import { afterEach, expect, it, vi } from "vitest";

const heading = () => document.querySelector("h1")?.textContent;
const text = () => document.getElementById("app").textContent;
const tap = (name) => [...document.querySelectorAll("button")].find((button) => button.textContent === name).click();
const press = () => window.__KOLLAB_BACK__();
const LINK = "https://relay.example/relay/v1/phone/#v=1&id=" + "a".repeat(32) + "&room=" + "b".repeat(64) + "&host=" + "c".repeat(64) +
  "&expires=" + (Math.floor(Date.now() / 1000) + 300);

/** Opens the store app on a phone without a computer. */
async function open({ agreed = true, invoke = vi.fn() } = {}) {
  document.documentElement.dataset.storeBuild = "true";
  document.body.innerHTML = '<div id="app"></div>';
  vi.stubGlobal("location", { search: "", hash: "", pathname: "/", replace: vi.fn() });
  window.__TAURI_INTERNALS__ = { invoke };
  if (agreed) localStorage.setItem("kollab.phone.ai-consent", "1");
  vi.resetModules();
  await import("../../../../desktop/mobile/app.js");
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
  document.head.innerHTML = "";
  document.body.innerHTML = "";
  document.documentElement.className = "";
  delete document.documentElement.dataset.storeBuild;
  delete window.__TAURI_INTERNALS__;
  delete window.__KOLLAB_BACK__;
});

it("leaves the app only from the start screen", async () => {
  await open({ agreed: false });
  expect(press()).toBe(false);
  tap("Pair a Computer");
  expect(heading()).toBe("Where Your Messages Go");
  expect(press()).toBe(true);
  expect(text()).toContain("Try the Demo");
  expect(press()).toBe(false);
});

it("goes from the paste screen to the link screen, then to the start screen", async () => {
  await open();
  tap("Pair a Computer");
  tap("Paste Link Instead");
  expect(document.querySelector("textarea")).not.toBeNull();
  expect(press()).toBe(true);
  expect(text()).toContain("Scan QR Code");
  expect(document.querySelector("textarea")).toBeNull();
  expect(press()).toBe(true);
  expect(text()).toContain("Try the Demo");
});

it("stops the camera on the scan screen", async () => {
  const invoke = vi.fn((command) => command.endsWith("check_permissions") ? Promise.resolve({ camera: "granted" }) : new Promise(() => {}));
  await open({ invoke });
  tap("Pair a Computer");
  tap("Scan QR Code");
  await vi.waitFor(() => expect(text()).toContain("Point at the QR code"));
  expect(press()).toBe(true);
  expect(text()).toContain("Scan QR Code");
  expect(document.documentElement.classList.contains("scanning")).toBe(false);
  expect(invoke).toHaveBeenCalledWith("plugin:barcode-scanner|cancel", undefined);
});

it("cancels a connection that is being checked and keeps the link", async () => {
  vi.stubGlobal("fetch", vi.fn((_url, { signal }) => new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(new Error("aborted"))))));
  await open();
  tap("Pair a Computer");
  tap("Paste Link Instead");
  document.querySelector("textarea").value = LINK;
  tap("Link This Phone");
  await vi.waitFor(() => expect(text()).toContain("Connecting to your Kollab computer"));
  expect(press()).toBe(true);
  await vi.waitFor(() => expect(document.querySelector("textarea")?.value).toBe(LINK));
});
