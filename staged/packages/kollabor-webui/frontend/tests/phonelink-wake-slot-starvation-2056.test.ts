import { afterEach, describe, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";
import { PhoneTransport, RequestSlots } from "../src/phonelink/phone-transport";

describe("PhoneLink wake probe slot isolation (#2056)", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("probes an open socket without dropping in-flight normal requests", async () => {
    await sodium.ready;
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", { OPEN: 1 });
    const transport = new PhoneTransport(
      { host: "a".repeat(64), id: "b".repeat(32), approved: true } as never,
      () => {},
    );
    const socket = { readyState: 1, send: vi.fn(), close: vi.fn() } as unknown as WebSocket;
    const internal = transport as unknown as {
      socket: WebSocket | null;
      slots: RequestSlots;
      pending: Map<string, { resolve: (value: unknown) => void; reject: (reason: Error) => void }>;
      send: (kind: string, payload: unknown, id: string) => Promise<void>;
    };
    internal.socket = socket;
    internal.slots = new RequestSlots();
    await internal.slots.acquire("normal");
    await internal.slots.acquire("normal");
    const inFlightReject = vi.fn();
    internal.pending.set("in-flight-normal", {
      resolve: vi.fn(),
      reject: inFlightReject,
    });
    const send = vi.spyOn(internal, "send").mockImplementation(async (kind, _payload, id) => {
      if (kind === "request")
        queueMicrotask(() => internal.pending.get(id)?.resolve({ accepted: true }));
    });

    try {
      const waking = transport.wake();
      await Promise.resolve();
      await Promise.resolve();
      await vi.advanceTimersByTimeAsync(2000);
      await waking;

      expect(send).toHaveBeenCalledWith(
        "request",
        {
          method: "phone_diagnostic",
          arguments: { event: "wake_probe" },
          timeout_ms: 2000,
        },
        expect.any(String),
      );
      expect(socket.close).not.toHaveBeenCalled();
      expect(inFlightReject).not.toHaveBeenCalled();
      expect(internal.slots.inUse).toBe(2);
    } finally {
      transport.close();
    }
  });
});
