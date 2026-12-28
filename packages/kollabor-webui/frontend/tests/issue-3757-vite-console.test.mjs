import assert from "node:assert/strict";
import test from "node:test";
import { launchAcceptanceBrowser, makeFixtures, openPage } from "./learn-browser-acceptance.mjs";

test("development client errors do not hide application errors", async () => {
  const browser = await launchAcceptanceBrowser();
  try {
    const view = await openPage(browser, "http://example.test", makeFixtures());
    await view.page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/") return route.fulfill({ contentType: "text/html", body: '<script src="/@vite/client"></script><script src="/app.js"></script>' });
      if (url.pathname === "/@vite/client") return route.fulfill({ contentType: "text/javascript", body: 'console.error("vite connection lost")' });
      if (url.pathname === "/app.js") return route.fulfill({ contentType: "text/javascript", body: 'console.error("application error")' });
      return route.abort();
    });
    await view.page.goto("http://example.test/", { waitUntil: "load" });
    assert.deepEqual(view.consoleErrors, ["application error"]);
  } finally {
    await browser.close();
  }
});
