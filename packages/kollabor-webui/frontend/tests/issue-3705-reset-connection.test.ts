import { expect, it, vi } from "vitest";

import { openPage } from "./learn-browser-acceptance.mjs";

it("asks again for a file of the page when the test server resets the connection", async () => {
  let handle!: (route: unknown) => Promise<unknown>;
  const page = {
    setDefaultTimeout: vi.fn(), on: vi.fn(), isClosed: () => false,
    route: async (_all: string, handler: typeof handle) => { handle = handler; },
  };
  const context = { addInitScript: vi.fn(), newPage: async () => page };
  await openPage({ newContext: async () => context } as never, "http://127.0.0.1:5173", {} as never);

  const fetch = vi.fn(async (_options: { maxRetries?: number }) => "the file");
  await handle({
    request: () => ({ url: () => "http://127.0.0.1:5173/assets/app.js", resourceType: () => "script" }),
    fulfill: vi.fn(), fetch,
  });
  // Playwright repeats a reset connection only this many times, and never without the option.
  expect(fetch.mock.calls[0][0].maxRetries).toBeGreaterThan(0);
});
