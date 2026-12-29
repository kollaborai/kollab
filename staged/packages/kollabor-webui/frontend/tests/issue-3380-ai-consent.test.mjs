// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

const buttons = () => [...document.querySelectorAll("button")].map((button) => button.textContent);
const tap = (label) => [...document.querySelectorAll("button")].find((button) => button.textContent === label).click();
const START = ["Pair a Computer", "Try the Demo"];
const ASK = ["Agree and Continue", "Not Now"];
const LINK = ["Scan QR Code", "Paste Link Instead", "Back"];

/** Opens the store app, as a launch of the phone app does. */
async function open(search = "") {
  document.documentElement.dataset.storeBuild = "true";
  document.body.innerHTML = '<div id="app"></div>';
  vi.stubGlobal("location", { search, hash: "", replace: vi.fn(), reload: vi.fn() });
  vi.resetModules();
  await import("../../../../desktop/mobile/app.js");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  document.body.innerHTML = "";
  delete document.documentElement.dataset.storeBuild;
});

describe("the store app asks before messages can reach an AI provider (#3380)", () => {
  it("names who gets the messages, and shows no way to pair before the person agrees", async () => {
    await open();
    tap("Pair a Computer");
    expect(buttons()).toEqual(ASK);
    expect(document.body.textContent).toMatch(/your computer sends it to the AI provider set up there/);
    expect(document.querySelector("a").href).toBe("https://kollabor.ai/privacy");
    tap("Agree and Continue");
    expect(buttons()).toEqual(LINK);
  });

  it("asks once", async () => {
    await open();
    tap("Pair a Computer");
    tap("Agree and Continue");
    await open();
    tap("Pair a Computer");
    expect(buttons()).toEqual(LINK);
  });

  it("goes back to the first screen on Not Now, and asks again next time", async () => {
    await open();
    tap("Pair a Computer");
    tap("Not Now");
    expect(buttons()).toEqual(START);
    tap("Pair a Computer");
    expect(buttons()).toEqual(ASK);
  });

  it("leads back to the first screen after the person agreed", async () => {
    await open();
    tap("Pair a Computer");
    tap("Agree and Continue");
    tap("Back");
    expect(buttons()).toEqual(START);
  });

  it("leads back to the app on a phone that has a link", async () => {
    localStorage.setItem("kollab.phone.ai-consent", "1");
    localStorage.setItem("kollab.phonelink.identity.v1", "{}");
    await open("?relink=1");
    tap("Back");
    expect(location.replace).toHaveBeenCalledWith("./index.html");
  });

  it("asks a person who comes from the demo too", async () => {
    await open("?relink=1");
    expect(buttons()).toEqual(ASK);
  });

  it("still lets a person pair when the phone cannot save the answer", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    await open();
    tap("Pair a Computer");
    tap("Agree and Continue");
    expect(buttons()).toEqual(LINK);
  });
});
