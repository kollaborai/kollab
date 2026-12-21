import { afterEach, describe, expect, it, vi } from "vitest";
import { createTerminalSocket, TerminalHttpSocket } from "@/components/terminal/terminal-http-socket";
import sodium from "libsodium-wrappers";
import { PhoneTransport } from "../src/phonelink/phone-transport";

const request = vi.hoisted(() => vi.fn());
vi.mock("@/lib/code-fetch", () => ({ codeFetch: request }));

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  request.mockReset();
  vi.unstubAllGlobals();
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

  it("tunnels engine WebSockets through the phone mux and keeps auth host-side", async () => {
    await sodium.ready;
    class NativeWebSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      constructor(readonly url: string) {}
    }
    vi.stubGlobal("location", new URL("https://phone.example/"));
    vi.stubGlobal("window", { fetch: vi.fn(), WebSocket: NativeWebSocket });
    const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
    const ops: Record<string, unknown>[] = [];
    const lanes: string[] = [];
    vi.spyOn(transport, "phoneMuxPacket").mockImplementation(async (packet, _signal, lane) => {
      ops.push(packet);
      lanes.push(lane ?? "stream");
      if (packet.op === "WS_MSG" && !packet.data) return new Promise(() => {});
      return packet.op === "WS_OPEN" ? { opened: true } : { sent: true };
    });
    transport.installFetch();
    const socket = createTerminalSocket("/engine/sessions/s/code/terminal", "s");
    const opened = new Promise<void>((resolve) => { socket.onopen = () => resolve(); });
    await opened;
    socket.send('{"type":"auth","token":"host-only"}');
    socket.send('{"type":"open","cols":80,"rows":24}');
    socket.send('{"type":"resize","cols":90,"rows":30}');
    await vi.waitFor(() => expect(ops.filter((packet) => packet.op === "WS_MSG" && packet.data).length).toBe(2));
    expect(ops[0]).toMatchObject({ op: "WS_OPEN", path: "/sessions/s/code/terminal" });
    expect(ops.some((packet) => String(packet.data).includes("host-only"))).toBe(false);
    expect(ops.filter((packet) => packet.op === "WS_MSG" && packet.data).map((packet) => packet.data)).toEqual([
      '{"type":"open","cols":80,"rows":24}',
      '{"type":"resize","cols":90,"rows":30}',
    ]);
    expect(lanes.every((lane) => lane === "stream")).toBe(true);
    socket.close();
  });

  it("reads legacy terminal HTTP polls in the stream lane", async () => {
    await sodium.ready;
    vi.stubGlobal("location", new URL("https://phone.example/"));
    const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
    const internal = transport as unknown as {
      incoming: Uint8Array | null;
      slots: { configure(lanes: unknown): void };
      packet(packet: Record<string, unknown>, signal?: AbortSignal, lane?: string): Promise<Record<string, unknown>>;
    };
    internal.incoming = new Uint8Array([1]);
    internal.slots.configure({ normal: 4, stream: 12 });
    vi.spyOn(transport, "connect").mockResolvedValue();
    const reads: string[] = [];
    vi.spyOn(internal, "packet").mockImplementation(async (packet, _signal, lane) => {
      if (packet.op === "read") {
        reads.push(lane ?? "normal");
        return { type: "headers", status: 200, headers: [["content-type", "application/json"]] };
      }
      return {};
    });

    const response = await transport.fetch("/terminal/links/legacy-link/poll", {
      method: "POST",
      body: JSON.stringify({ ack: 0 }),
    });
    await response.body?.cancel();

    expect(reads.length).toBeGreaterThan(0);
    expect(reads.every((lane) => lane === "stream")).toBe(true);
  });
});
