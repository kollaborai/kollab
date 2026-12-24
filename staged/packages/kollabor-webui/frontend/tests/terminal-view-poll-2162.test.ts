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

it("aborts an active poll while its terminal view is inactive and resumes on activation", async () => {
  vi.stubGlobal("document", { hidden: false, addEventListener: vi.fn(), removeEventListener: vi.fn() });

  request.mockImplementation((path: string, init: RequestInit = {}) => {
    if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "view-link" } }));
    if (path.endsWith("/poll")) {
      return new Promise((_, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
      });
    }
    return Promise.resolve(json({ ok: true }));
  });

  const socket = new TerminalHttpSocket("view-session");
  const polls = () => request.mock.calls.filter(([path]) => String(path).endsWith("/poll"));
  await vi.waitFor(() => expect(polls()).toHaveLength(1));
  expect(polls()[0]?.[1]?.signal?.aborted).toBe(false);

  socket.setPollingEnabled(false);
  await vi.waitFor(() => expect(polls()[0]?.[1]?.signal?.aborted).toBe(true));
  expect(polls()).toHaveLength(1);

  socket.setPollingEnabled(true);
  await vi.waitFor(() => expect(polls()).toHaveLength(2));
  expect(polls()[1]?.[1]?.signal?.aborted).toBe(false);

  socket.close();
  await vi.waitFor(() => expect(request.mock.calls.some(([path, init]) => path === "/terminal/links/view-link" && init.method === "DELETE")).toBe(true));
});
