import { afterEach, expect, it, vi } from "vitest";
import { TerminalHttpSocket } from "@/components/terminal/terminal-http-socket";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/code-fetch", () => ({ codeFetch: request }));

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  request.mockReset();
  vi.unstubAllGlobals();
});

it("aborts a hidden-page poll and resumes one poll when the page becomes visible", async () => {
  let hidden = false;
  const listeners = new Map<string, EventListener>();
  vi.stubGlobal("document", {
    get hidden() { return hidden; },
    addEventListener: (name: string, listener: EventListener) => listeners.set(name, listener),
    removeEventListener: (name: string) => listeners.delete(name),
  });

  request.mockImplementation((path: string, init: RequestInit = {}) => {
    if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-hidden" } }));
    if (path.endsWith("/poll")) {
      return new Promise((resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
        void resolve;
      });
    }
    return Promise.resolve(json({ ok: true }));
  });

  const socket = new TerminalHttpSocket("session-hidden");
  const polls = () => request.mock.calls.filter(([path]) => String(path).endsWith("/poll"));
  await vi.waitFor(() => expect(polls()).toHaveLength(1));
  const firstPoll = request.mock.calls.find(([path]) => String(path).endsWith("/poll"));
  expect(firstPoll?.[1]?.signal?.aborted).toBe(false);

  hidden = true;
  listeners.get("visibilitychange")?.(new Event("visibilitychange"));
  await vi.waitFor(() => expect(firstPoll?.[1]?.signal?.aborted).toBe(true));
  expect(polls()).toHaveLength(1);

  hidden = false;
  listeners.get("visibilitychange")?.(new Event("visibilitychange"));
  await vi.waitFor(() => expect(polls()).toHaveLength(2));
  expect(polls()[1]?.[1]?.signal?.aborted).toBe(false);
  socket.close();
  await vi.waitFor(() => expect(request.mock.calls.some(([path, init]) => path === "/terminal/links/link-hidden" && init.method === "DELETE")).toBe(true));
});
