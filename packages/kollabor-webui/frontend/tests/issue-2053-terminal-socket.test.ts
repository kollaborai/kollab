import { afterEach, describe, expect, it, vi } from "vitest";
import { TerminalHttpSocket } from "@/components/terminal/terminal-http-socket";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/code-fetch", () => ({ codeFetch: request }));

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  request.mockReset();
});

describe("TerminalHttpSocket fallback (#2053)", () => {
  it("sends open before starting its first poll", async () => {
    const order: string[] = [];
    let finishOpen!: (response: Response) => void;
    request.mockImplementation((path: string) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link" } }));
      if (path.endsWith("/messages")) {
        order.push("open-start");
        return new Promise<Response>((resolve) => { finishOpen = (response) => {
          order.push("open-finish");
          resolve(response);
        }; });
      }
      if (path.endsWith("/poll")) {
        order.push("poll");
        return new Promise(() => {});
      }
      return Promise.resolve(json({ ok: true }));
    });
    const socket = new TerminalHttpSocket("session");
    socket.send(JSON.stringify({ type: "open", cols: 80, rows: 24 }));
    await vi.waitFor(() => expect(order).toEqual(["open-start"]));
    finishOpen(json({ messages: [] }));
    await vi.waitFor(() => expect(order).toEqual(["open-start", "open-finish", "poll"]));
    socket.close();
  });

  it("aborts the active poll and ignores repeated close calls", async () => {
    let pollSignal: AbortSignal | undefined;
    request.mockImplementation((path: string, init: RequestInit) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link" } }));
      if (path.endsWith("/poll")) {
        pollSignal = init.signal ?? undefined;
        return new Promise(() => {});
      }
      return Promise.resolve(json({ ok: true, messages: [] }));
    });
    const socket = new TerminalHttpSocket("session");
    await vi.waitFor(() => expect(pollSignal).toBeDefined());
    const close = vi.fn();
    socket.onclose = close;
    socket.close();
    socket.close();
    await vi.waitFor(() => expect(close).toHaveBeenCalledTimes(1));
    expect(pollSignal?.aborted).toBe(true);
  });
});
