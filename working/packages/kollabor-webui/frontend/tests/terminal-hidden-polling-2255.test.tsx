// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useTerminalWsConnection } from "../src/components/terminal/use-terminal-ws-connection";

const sockets: FakeSocket[] = [];

class FakeSocket {
  readyState = 0;
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: unknown) => void) | null = null;
  onclose: ((event: unknown) => void) | null = null;
  polling: boolean[] = [];

  send(): void {}
  close(): void {}

  setPollingEnabled(enabled: boolean): void {
    this.polling.push(enabled);
  }
}

vi.mock("@/components/terminal/terminal-http-socket", () => ({
  createTerminalSocket: () => {
    const socket = new FakeSocket();
    sockets.push(socket);
    return socket;
  },
}));

vi.mock("@/lib/code-fetch", () => ({
  codeTerminalUrl: async () => "http://engine/code/terminal",
  codeToken: async () => "token",
}));

let host: HTMLDivElement;
let root: Root;

function Probe({ identity }: { identity: string }) {
  useTerminalWsConnection({
    sessionId: "hidden-poll-session",
    workspace: "/repo",
    identity,
    pollingEnabled: true,
  });
  return null;
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  sockets.length = 0;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("terminal hidden polling (#2255)", () => {
  it("pauses the HTTP fallback poller when the terminal view unmounts", async () => {
    await act(async () => {
      root.render(createElement(Probe, { identity: `hidden-poll-${crypto.randomUUID()}` }));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(sockets).toHaveLength(1);
    expect(sockets[0].polling).toContain(true);

    await act(async () => root.unmount());

    expect(sockets[0].polling).toContain(false);
  });
});
