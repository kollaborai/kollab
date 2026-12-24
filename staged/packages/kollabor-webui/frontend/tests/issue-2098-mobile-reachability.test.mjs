// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const DIRECTORY = "https://relay.example/relay/v1/phone/";
const INVITE = DIRECTORY + "#v=1&id=" + "a".repeat(32) + "&room=" + "b".repeat(64) + "&host=" + "c".repeat(64) + "&expires=" + (Math.floor(Date.now() / 1000) + 300);

async function boot(saved = null) {
  document.body.innerHTML = '<div id="app"></div>';
  vi.stubGlobal("location", { search: "", replace: vi.fn() });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
    protocol: "kollab-phonelink/1", ready: true,
  }))));
  if (saved) localStorage.setItem("kollab.phone.directory", saved);
  else localStorage.removeItem("kollab.phone.directory");
  vi.resetModules();
  await import("../../../../desktop/mobile/app.js");
  return globalThis.location;
}

async function startInvite(waitForFetch = true) {
  document.querySelector('button.link').click();
  const field = document.querySelector("textarea");
  field.value = INVITE;
  Array.from(document.querySelectorAll("button")).find((button) => button.textContent === "Link This Phone").click();
  if (waitForFetch) await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
}

beforeEach(() => {
  vi.useRealTimers();
  vi.stubGlobal("navigator", { onLine: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.body.innerHTML = "";
});

describe("PhoneLink mobile reachability (#2098)", () => {
  it("opens a saved directory without gating the loader's offline cache", async () => {
    const location = await boot(DIRECTORY);
    expect(fetch).not.toHaveBeenCalled();
    expect(location.replace).toHaveBeenCalledWith(DIRECTORY);
  });

  it("lets an offline invite reach the loader's verified cache", async () => {
    vi.stubGlobal("navigator", { onLine: false });
    const location = await boot();
    await startInvite(false);
    await vi.waitFor(() => expect(location.replace).toHaveBeenCalledWith(INVITE));
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each([
    [404, { protocol: "kollab-phonelink/1", ready: true }],
    [503, { protocol: "kollab-phonelink/1", ready: true }],
    [200, { protocol: "kollab-phonelink/1", ready: false }],
    [200, { protocol: "other/1", ready: true }],
  ])("keeps HTTP %i or an invalid status payload on the relink screen", async (status, payload) => {
    const location = await boot();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(payload), { status })));
    await startInvite();
    await vi.waitFor(() => expect(document.body.textContent).toContain("Check this phone's internet connection"));
    expect(document.body.textContent).toContain("Check this phone's internet connection");
    expect(fetch).toHaveBeenCalledWith(DIRECTORY + "status", expect.objectContaining({ mode: "cors" }));
  });

  it("aborts on timeout and clears the timer when a request finishes", async () => {
    vi.useFakeTimers();
    const location = await boot();
    const pending = new Promise(() => {});
    vi.stubGlobal("fetch", vi.fn((_url, options) => {
      globalThis.requestSignal = options.signal;
      return pending;
    }));
    const start = startInvite();
    await vi.advanceTimersByTimeAsync(10_000);
    await start;
    expect(globalThis.requestSignal.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
    expect(location.replace).not.toHaveBeenCalled();
  });

  it("clears the timeout after success and lets the user cancel a pending probe", async () => {
    vi.useFakeTimers();
    const location = await boot();
    await startInvite();
    await vi.waitFor(() => expect(location.replace).toHaveBeenCalledWith(INVITE));
    expect(vi.getTimerCount()).toBe(0);

    vi.resetModules();
    document.body.innerHTML = '<div id="app"></div>';
    location.replace.mockClear();
    vi.stubGlobal("fetch", vi.fn((_url, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
    })));
    localStorage.removeItem("kollab.phone.directory");
    await import("../../../../desktop/mobile/app.js");
    await startInvite();
    const cancel = Array.from(document.querySelectorAll("button")).find((el) => el.textContent === "Cancel");
    expect(cancel).toBeTruthy();
    cancel.click();
    await vi.waitFor(() => expect(document.body.textContent).toContain("Paste the link from Settings"));
    expect(location.replace).not.toHaveBeenCalled();
  });
});
