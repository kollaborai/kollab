import { describe, expect, it, vi } from "vitest";

import { openPage } from "./learn-browser-acceptance.mjs";

const BASE = "http://127.0.0.1:5173";

/** Open a page in a stand-in for the browser, and get what happens to each request of that page. */
async function requestsOf(closed = false) {
  let handle!: (route: unknown) => Promise<unknown>;
  const page = {
    setDefaultTimeout: vi.fn(), on: vi.fn(), isClosed: () => closed,
    route: async (_all: string, handler: typeof handle) => { handle = handler; },
  };
  const context = { addInitScript: vi.fn(), newPage: async () => page };
  await openPage({ newContext: async () => context } as never, BASE, { respond: async () => "the engine" } as never);
  return async (path: string, resourceType: string, fetch = async (): Promise<string> => "the file") => {
    const route = {
      request: () => ({ url: () => new URL(path, BASE).href, resourceType: () => resourceType }),
      continue: vi.fn(async () => "browser"), fulfill: vi.fn(async () => "test"), abort: vi.fn(), fetch: vi.fn(fetch),
    };
    return { answer: await handle(route), route };
  };
}

describe("the files of a test's page", () => {
  it.each(["script", "stylesheet", "image", "font"])("do not go through the browser's network: %s", async (type) => {
    const { route } = await (await requestsOf())("/src/main.tsx", type);
    expect(route.fulfill).toHaveBeenCalledWith({ response: "the file" });
    expect(route.continue).not.toHaveBeenCalled();
  });

  it.each([
    ["the page itself, which could not connect to this computer otherwise", "/", "document"],
    ["a stream, because it never ends", "/events", "eventsource"],
  ])("leaves %s to the browser", async (_what, path, type) => {
    const { answer, route } = await (await requestsOf())(path, type);
    expect(answer).toBe("browser");
    expect(route.fetch).not.toHaveBeenCalled();
  });

  it.each(["/sessions", "http://127.0.0.1:7433/sessions", "http://127.0.0.1:8080/sessions"])("still answers the engine's calls itself: %s", async (url) => {
    expect((await (await requestsOf())(url, "fetch")).answer).toBe("the engine");
  });

  it("says when a file cannot be had, but not after the page was closed", async () => {
    const gone = async () => { throw new Error("closed"); };
    await expect((await requestsOf())("/src/main.tsx", "script", gone)).rejects.toThrow("closed");
    await expect((await requestsOf(true))("/src/main.tsx", "script", gone)).resolves.toBeDefined();
  });

  it.each([
    "route.fulfill: Fetch response has been disposed",
    "route.fetch: Request context disposed.",
    "route.fetch: Target page, context or browser has been closed",
  ])("ignores a file that is on its way while the browser closes: %s", async (message) => {
    const closing = async () => { throw new Error(message); };
    await expect((await requestsOf())("/src/main.tsx", "script", closing)).resolves.toBeDefined();
  });
});
