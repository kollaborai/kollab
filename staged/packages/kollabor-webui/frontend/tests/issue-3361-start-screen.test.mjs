// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { erasePhoneData } from "../src/phonelink/erase";

const DIRECTORY = "kollab.phone.directory";
const buttons = () => [...document.querySelectorAll("button")].map((button) => button.textContent);
const loader = () => document.head.querySelector('script[src="./loader.js"]');

/** Opens the store app on a phone that has scanned a code before. */
async function open(hash = "") {
  document.documentElement.dataset.storeBuild = "true";
  document.body.innerHTML = '<div id="app"></div>';
  vi.stubGlobal("location", { search: "", hash, replace: vi.fn(), reload: vi.fn() });
  localStorage.setItem(DIRECTORY, "https://relay.example/relay/v1/phone/");
  vi.resetModules();
  await import("../../../../desktop/mobile/app.js");
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
  document.head.innerHTML = "";
  document.body.innerHTML = "";
  delete document.documentElement.dataset.storeBuild;
});

describe("the store app's start screen (#3361)", () => {
  it("is back when the phone has no link: unpaired, or closed before pairing finished", async () => {
    await open();
    expect(buttons()).toEqual(["Pair a Computer", "Try the Demo"]);
    expect(loader()).toBeNull();
    expect(location.replace).not.toHaveBeenCalled();
  });

  it.each([
    ["a paired phone", () => localStorage.setItem("kollab.phonelink.identity.v1", "{}")],
    ["a phone that is still pairing", () => sessionStorage.setItem("kollab.phonelink.pending.v1", "{}")],
  ])("stays out of the way of %s", async (_name, save) => {
    save();
    await open();
    expect(loader()).not.toBeNull();
    expect(buttons()).toEqual([]);
  });

  it("stays out of the way of a freshly scanned code", async () => {
    await open("#v=1&room=" + "b".repeat(64));
    expect(loader()).not.toBeNull();
  });

  it("unpairing erases the saved relay address too", async () => {
    await open();
    await erasePhoneData(false);
    expect(localStorage.getItem(DIRECTORY)).toBeNull();
  });
});
