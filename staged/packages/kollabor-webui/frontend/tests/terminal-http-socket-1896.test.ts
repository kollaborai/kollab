import { afterEach, describe, expect, it, vi } from "vitest";
import { createTerminalSocket, TerminalHttpSocket } from "@/components/terminal/terminal-http-socket";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/code-fetch", () => ({ codeFetch: request }));

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  request.mockReset();
  vi.unstubAllGlobals();
});

describe("terminal HTTP socket (#1896)", () => {
  it("uses an HTTP socket for relative engine URLs and a WebSocket for absolute URLs", async () => {
    class FakeWebSocket {
      constructor(readonly url: string) {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket);
    request.mockImplementation((path: string, init: RequestInit) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-0" } }));
      if (path.endsWith("/poll")) return new Promise(() => {});
      if (init.method === "DELETE") return Promise.resolve(json({ ok: true }));
      return Promise.resolve(json({ messages: [] }));
    });
    const httpSocket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    expect(httpSocket).toBeInstanceOf(TerminalHttpSocket);
    expect(createTerminalSocket("wss://engine.example/sessions/a/code/terminal", "a")).toBeInstanceOf(FakeWebSocket);
    await vi.waitFor(() => expect(request).toHaveBeenCalled());
    httpSocket.close();
    await vi.waitFor(() => expect(request.mock.calls.some(([, init]) => init.method === "DELETE")).toBe(true));
  });

  it("drops auth and posts queued messages in order after opening a link", async () => {
    request.mockImplementation((path: string, init: RequestInit) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-1" } }));
      if (path.endsWith("/poll")) return new Promise(() => {});
      if (init.method === "DELETE") return Promise.resolve(json({ ok: true }));
      return Promise.resolve(json({ messages: [] }));
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    socket.send(JSON.stringify({ type: "auth", token: "secret" }));
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    socket.send(JSON.stringify({ type: "open", cols: 80, rows: 24 }));
    socket.send(JSON.stringify({ type: "input", data: "hi" }));
    await vi.waitFor(() => expect(request.mock.calls.some(([path]) => path === "/terminal/links/link-1/messages")).toBe(true));
    const post = request.mock.calls.find(([path]) => path === "/terminal/links/link-1/messages");
    expect(post?.[1]?.method).toBe("POST");
    const body = JSON.parse(post?.[1]?.body as string);
    expect(body.messages.map((message: string) => JSON.parse(message).type)).toEqual(["open", "input"]);
    socket.close();
    await vi.waitFor(() => expect(request.mock.calls.some(([, init]) => init.method === "DELETE")).toBe(true));
  });

  it("delivers poll messages and deletes the link on close", async () => {
    let polls = 0;
    request.mockImplementation((path: string, init: RequestInit) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-2" } }));
      if (path.endsWith("/poll") && polls++ === 0) return Promise.resolve(json({ ack: 3, messages: [{ type: "output", data: "ok" }] }));
      if (init.method === "DELETE") return Promise.resolve(json({ ok: true }));
      return new Promise(() => {});
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    const message = vi.fn();
    socket.onmessage = message;
    await vi.waitFor(() => expect(message).toHaveBeenCalled());
    expect(message).toHaveBeenCalledWith(expect.objectContaining({ data: JSON.stringify({ type: "output", data: "ok" }) }));
    socket.close();
    await vi.waitFor(() => expect(request).toHaveBeenCalledWith("/terminal/links/link-2", expect.objectContaining({ method: "DELETE" }), expect.anything()));
  });

  it("fires error and close once when a request fails", async () => {
    request.mockImplementation((path: string) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-3" } }));
      if (path.endsWith("/poll")) return new Promise(() => {});
      return Promise.resolve(json({}, 502));
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    const error = vi.fn();
    const close = vi.fn();
    socket.onerror = error;
    socket.onclose = close;
    await vi.waitFor(() => expect(request.mock.calls.some(([path]) => String(path).endsWith("/poll"))).toBe(true));
    socket.send(JSON.stringify({ type: "open" }));
    await vi.waitFor(() => expect(error).toHaveBeenCalledTimes(1));
    expect(error).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("fires error and close when a poll fails", async () => {
    request.mockImplementation((path: string) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-4" } }));
      return Promise.resolve(json({}, 502));
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    const error = vi.fn();
    const close = vi.fn();
    socket.onerror = error;
    socket.onclose = close;
    await vi.waitFor(() => expect(error).toHaveBeenCalledTimes(1));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("uses the HTTP socket when the engine is reached through the web UI's /engine proxy", () => {
    class FakeWebSocket {
      constructor(readonly url: string) {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket);
    request.mockImplementation(() => new Promise(() => {}));
    expect(createTerminalSocket("ws://10.1.2.3:8080/engine/sessions/a/code/terminal", "a")).toBeInstanceOf(TerminalHttpSocket);
    expect(createTerminalSocket("ws://127.0.0.1:7433/sessions/a/code/terminal", "a")).toBeInstanceOf(FakeWebSocket);
  });

  it("ends once when an answer is marked closed, whatever the message says", async () => {
    request.mockImplementation((path: string, init: RequestInit) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-9" } }));
      if (path.endsWith("/poll")) return Promise.resolve(json({ ack: null, closed: true, messages: [{ type: "error", message: "The terminal is turned off in settings." }] }));
      if (init.method === "DELETE") return Promise.resolve(json({ ok: true }));
      return Promise.resolve(json({ messages: [] }));
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    const seen: string[] = [];
    socket.onmessage = (event) => seen.push(JSON.parse(event.data).message);
    const closed = vi.fn();
    socket.onclose = closed;
    await vi.waitFor(() => expect(closed).toHaveBeenCalledTimes(1));
    expect(seen).toEqual(["The terminal is turned off in settings."]);
    const polls = request.mock.calls.filter(([path]) => String(path).endsWith("/poll")).length;
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(request.mock.calls.filter(([path]) => String(path).endsWith("/poll")).length).toBe(polls);
  });

  it("closes after delivering the daemon-outdated message", async () => {
    request.mockImplementation((path: string) => {
      if (path === "/terminal/links") return Promise.resolve(json({ data: { link: "link-5" } }));
      if (path.endsWith("/poll")) {
        return Promise.resolve(json({ ack: null, closed: true, messages: [{ type: "error", message: "This agent runs older code.", code: "daemon_outdated" }] }));
      }
      return Promise.resolve(json({ ok: true }));
    });
    const socket = createTerminalSocket("/engine/sessions/a/code/terminal", "a");
    const message = vi.fn();
    const close = vi.fn();
    socket.onmessage = message;
    socket.onclose = close;
    await vi.waitFor(() => expect(close).toHaveBeenCalledTimes(1));
    expect(JSON.parse(message.mock.calls[0][0].data).code).toBe("daemon_outdated");
  });
});
