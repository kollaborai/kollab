import { afterEach, describe, expect, it, vi } from "vitest";
import { createTerminalSocket, TerminalHttpSocket } from "../src/components/terminal/terminal-http-socket";

const request = vi.hoisted(() => vi.fn());
vi.mock("../src/lib/code-fetch", () => ({ codeFetch: request }));

afterEach(() => {
  request.mockReset();
  vi.unstubAllGlobals();
});

describe("terminal WebSocket proxy (#2073)", () => {
  it("uses the browser WebSocket for a remote Web UI engine proxy URL", () => {
    class FakeWebSocket {
      constructor(readonly url: string) {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket);

    const socket = createTerminalSocket(
      "ws://10.8.0.1:8080/engine/sessions/s1/code/terminal",
      "s1",
    );

    expect(socket).toBeInstanceOf(FakeWebSocket);
    expect((socket as FakeWebSocket).url).toBe(
      "ws://10.8.0.1:8080/engine/sessions/s1/code/terminal",
    );
  });

  it("keeps HTTP on a phone page whose tunnel carries no sockets", () => {
    vi.stubGlobal("WebSocket", class {});
    vi.stubGlobal("location", { pathname: "/relay/v1/phone/" });
    request.mockImplementation(() => new Promise(() => {}));
    const socket = createTerminalSocket("ws://10.8.0.1:8080/engine/sessions/s1/code/terminal", "s1");
    expect(socket).toBeInstanceOf(TerminalHttpSocket);
    socket.close();
  });
});
