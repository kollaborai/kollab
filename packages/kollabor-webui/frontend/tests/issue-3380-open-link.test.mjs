// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";

const tap = (label) => [...document.querySelectorAll("button")].find((button) => button.textContent === label).click();
const LINK = `https://relay.example/relay/v1/phone/#v=1&id=${"a".repeat(32)}&room=${"b".repeat(64)}&host=${"c".repeat(64)}&expires=`;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
  document.body.innerHTML = "";
  delete document.documentElement.dataset.storeBuild;
});

// "Try Again" on a code that expired reloads index.html, and the start screen shows there (#3380).
it.each(["/", "/index.html"])("a new link opens from %s", async (path) => {
  const at = new URL(path, "http://app.localhost");
  const loaded = vi.fn();
  // As in a browser: replace() loads nothing when only the part after "#" changes.
  vi.stubGlobal("location", {
    get search() { return at.search; },
    get hash() { return at.hash; },
    reload: () => loaded(at.href),
    replace(url) {
      const from = at.href.split("#")[0];
      at.href = new URL(url, at).href;
      if (at.href.split("#")[0] !== from) loaded(at.href);
    },
  });
  vi.spyOn(history, "replaceState").mockImplementation((_state, _title, url) => { at.href = new URL(url, at).href; });
  vi.stubGlobal("fetch", async () => Response.json({ protocol: "kollab-phonelink/1", ready: true }));
  document.documentElement.dataset.storeBuild = "true";
  document.body.innerHTML = '<div id="app"></div>';
  vi.resetModules();
  await import("../../../../desktop/mobile/app.js");

  tap("Pair a Computer");
  tap("Agree and Continue");
  tap("Paste Link Instead");
  document.querySelector("textarea").value = LINK + (Math.floor(Date.now() / 1000) + 300);
  tap("Link This Phone");

  await vi.waitFor(() => expect(loaded).toHaveBeenCalledOnce());
  expect(loaded.mock.calls[0][0]).toMatch(/^http:\/\/app\.localhost\/index\.html#v=1&id=a+&room=b+/);
});
