// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { erasePhoneData } from "../src/phonelink/erase";

beforeEach(() => {
  vi.stubGlobal("location", { reload: vi.fn() });
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("Unpair This Phone (#3380)", () => {
  it("leaves nothing that the app saved on the phone", async () => {
    for (const key of [
      "kollab.phonelink.identity.v1",
      "kollab.phone.ai-consent",
      "kollab:webui:composer-draft:v1:agent:conversation", // a message that was never sent
      "editor-expanded-folders-/home/me/shop",
      "kollab.sidebar.rooms",
    ]) localStorage.setItem(key, "saved");
    sessionStorage.setItem("kollab.phonelink.pending.v1", "{}");
    await erasePhoneData(false);
    expect(Object.keys(localStorage)).toEqual([]);
    expect(Object.keys(sessionStorage)).toEqual([]);
    expect(location.reload).toHaveBeenCalledOnce();
  });

  it("also erases what the open app saves while the erase runs", async () => {
    vi.stubGlobal("caches", {
      keys: async () => {
        localStorage.setItem("kollab.sidebar.rooms", "saved late");
        return [];
      },
    });
    await erasePhoneData(false);
    expect(Object.keys(localStorage)).toEqual([]);
  });

  it("also erases the time that the app lock saves when the page closes", async () => {
    window.addEventListener("pagehide", () => localStorage.setItem("kollab.phone.hidden-at.1", "1"), { once: true });
    await erasePhoneData(false);
    window.dispatchEvent(new Event("pagehide"));
    expect(Object.keys(localStorage)).toEqual([]);
  });
});
