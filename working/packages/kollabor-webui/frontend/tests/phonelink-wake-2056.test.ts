import { describe, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";
import {
  PhoneTransport,
  ReplySequenceWindow,
  RequestSlots,
  SendPace,
} from "../src/phonelink/phone-transport";

const HOST = "a".repeat(64);
const identity = () => ({ host: HOST, id: "b".repeat(32), approved: true } as never);

describe("PhoneLink wake and replay behavior (#2056)", () => {
  it("cancels the delayed retry and reconnects immediately on wake", async () => {
    vi.useFakeTimers();
    const transport = new PhoneTransport(identity(), () => {});
    const internal = transport as unknown as {
      retry: ReturnType<typeof setTimeout> | null;
      connect: () => Promise<void>;
    };
    const connect = vi.spyOn(transport, "connect").mockResolvedValue();
    internal.retry = setTimeout(() => {}, 3000);
    try {
      await transport.wake();
      expect(internal.retry).toBeNull();
      expect(connect).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(3000);
      expect(connect).toHaveBeenCalledTimes(1);
    } finally {
      transport.close();
      vi.useRealTimers();
    }
  });

  it("probes an open socket once and closes it when the wake probe fails", async () => {
    const transport = new PhoneTransport(identity(), () => {});
    const socket = { readyState: 1, close: vi.fn() } as unknown as WebSocket;
    const internal = transport as unknown as {
      socket: WebSocket | null;
      request: (...args: unknown[]) => Promise<unknown>;
    };
    internal.socket = socket;
    const request = vi.spyOn(internal, "request").mockRejectedValue(new Error("half-open"));
    try {
      await Promise.all([transport.wake(), transport.wake()]);
      expect(request).toHaveBeenCalledTimes(1);
      expect(request).toHaveBeenCalledWith(
        "phone_diagnostic",
        { event: "wake_probe" },
        expect.any(AbortSignal),
        2000,
        "wake",
      );
      expect(socket.close).toHaveBeenCalledTimes(1);
    } finally {
      transport.close();
      vi.restoreAllMocks();
    }
  });

  it("does not spend send pace on a queued send from an obsolete socket", async () => {
    await sodium.ready;
    vi.stubGlobal("WebSocket", { OPEN: 1 });
    const transport = new PhoneTransport(identity(), () => {});
    const pace = new SendPace();
    const staleSocket = { readyState: 3 } as WebSocket;
    const currentSocket = { readyState: 1, close: vi.fn() } as unknown as WebSocket;
    const internal = transport as unknown as {
      socket: WebSocket;
      pace: SendPace;
      key: string;
      session: string;
      hostSession: string;
      roomHash: string;
      hostBox: Uint8Array;
      send: (kind: string, payload: never, id: string) => Promise<void>;
      sending: Promise<void>;
    };
    internal.socket = staleSocket;
    internal.pace = pace;
    internal.key = "c".repeat(64);
    internal.session = "d".repeat(32);
    internal.hostSession = "e".repeat(32);
    internal.roomHash = "f".repeat(64);
    internal.hostBox = new Uint8Array(32);
    const before = (pace as unknown as { tokens: number }).tokens;
    let release = () => {};
    internal.sending = new Promise<void>((resolve) => { release = resolve; });
    const staleSend = internal.send("request", {}, "1".repeat(32));
    internal.socket = currentSocket;
    release();
    await expect(staleSend).rejects.toThrow();
    expect((pace as unknown as { tokens: number }).tokens).toBe(before);
    transport.close();
    vi.unstubAllGlobals();
  });

  it("evicts an aborted RequestSlots waiter immediately", async () => {
    const slots = new RequestSlots();
    await slots.acquire("normal");
    await slots.acquire("normal");
    const abort = new AbortController();
    const waiting = slots.acquire("normal", abort.signal).catch((error) => error);
    abort.abort(new DOMException("Aborted", "AbortError"));
    await Promise.resolve();
    expect((slots as unknown as { waiters: unknown[] }).waiters).toHaveLength(0);
    expect(await waiting).toMatchObject({ name: "AbortError" });
  });

  it("tracks reply replays without iterating the retained sequence set", () => {
    const window = new ReplySequenceWindow();
    for (let seq = 0; seq < 512; seq++) expect(window.accept(seq)).toBe(true);
    const iteration = vi.spyOn(Set.prototype, Symbol.iterator).mockImplementation(function* () {
      throw new Error("replay window scanned");
    });
    try {
      expect(window.accept(512)).toBe(true);
    } finally {
      iteration.mockRestore();
    }
  });

  it("clears inbound replay IDs when the transport closes", () => {
    const transport = new PhoneTransport(identity(), () => {});
    const internal = transport as unknown as { seen: Map<string, number> };
    internal.seen.set("1".repeat(32), 123);
    transport.close();
    expect(internal.seen.size).toBe(0);
  });
});
