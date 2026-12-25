import assert from "node:assert/strict";
import { afterEach, test, vi } from "vitest";
import { EngineApi } from "../src/api.ts";

afterEach(() => {
  vi.unstubAllGlobals();
});

test("concurrent unauthorized requests share one token refresh and all retry", async () => {
  let configRequests = 0;
  const attempts = new Map<string, number>();
  const authorization = new Map<string, string[]>();
  vi.stubGlobal("fetch", async (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    if (url === "/api/config") {
      configRequests += 1;
      return new Response(JSON.stringify({ token: configRequests === 1 ? "T1" : "T2" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    const path = new URL(url).pathname;
    const attempt = (attempts.get(path) ?? 0) + 1;
    attempts.set(path, attempt);
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
    authorization.set(path, [...(authorization.get(path) ?? []), headers.get("Authorization") ?? ""]);
    return new Response("{}", { status: attempt === 1 ? 401 : 200 });
  });

  const api = new EngineApi("http://engine");
  const responses = await Promise.all(
    ["/one", "/two", "/three"].map((path) => api.request(path)),
  );

  assert.deepEqual(responses.map(({ status }) => status), [200, 200, 200]);
  assert.equal(configRequests, 2, "one initial config fetch and one shared refresh");
  assert.deepEqual([...attempts.values()], [2, 2, 2]);
  assert.deepEqual([...authorization.values()], [
    ["Bearer T1", "Bearer T2"],
    ["Bearer T1", "Bearer T2"],
    ["Bearer T1", "Bearer T2"],
  ]);
});

test("malformed SSE data with a handler cancels its reader", async () => {
  let canceled = false;
  vi.stubGlobal("fetch", async (input: string | URL | Request) => {
    if (String(input) === "/api/config") return new Response("{}", { status: 200 });
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("data: {malformed}\n\n"));
      },
      cancel() {
        canceled = true;
      },
    });
    return new Response(body, { status: 200 });
  });

  await new EngineApi("http://engine").streamSse("/events", undefined, () => {}, undefined, () => {});

  assert.equal(canceled, true);
});
