import { afterEach, describe, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";
import { PhoneTransport, RequestSlots, SendPace } from "../src/phonelink/phone-transport";

const HOST_SESSION = "c".repeat(32);

describe("PhoneLink wake slot recovery (#2056)", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("recovers a half-open socket within the wake bound when normal slots are full", async () => {
    vi.useFakeTimers();
    const transport = new PhoneTransport({ host: "a".repeat(64), id: "b".repeat(32), approved: true } as never, () => {});
    const socket = { readyState: 1, send: vi.fn(), close: vi.fn() } as unknown as WebSocket;
    const internal = transport as unknown as {
      socket: WebSocket | null;
      slots: RequestSlots;
    };
    internal.socket = socket;
    internal.slots = new RequestSlots();
    await internal.slots.acquire("normal");
    await internal.slots.acquire("normal");
    const connect = vi.spyOn(transport, "connect").mockResolvedValue();
    const waking = transport.wake();
    try {
      await vi.advanceTimersByTimeAsync(2000);
      expect(socket.close).toHaveBeenCalledTimes(1);
      expect(connect).toHaveBeenCalledTimes(1);
      await waking;
    } finally {
      internal.slots.release("normal");
      internal.slots.release("normal");
      transport.close();
    }
  });

  it("starts a fresh pacing bucket after a new relay session opens", async () => {
    await sodium.ready;
    const host = sodium.crypto_sign_keypair();
    const hostKey = sodium.to_hex(host.publicKey);
    class FakeSocket {
      static OPEN = 1;
      readyState = 1;
      onmessage: ((event: { data: string }) => void) | null = null;
      onclose: ((event: { code: number }) => void) | null = null;
      constructor() {
        queueMicrotask(() => this.onmessage?.({ data: JSON.stringify({
          type: "peers", peers: [{ key: hostKey, session: HOST_SESSION }],
        }) }));
      }
      send() {}
      close() { this.readyState = 2; }
    }
    vi.stubGlobal("WebSocket", FakeSocket);
    vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
    vi.stubGlobal("localStorage", { setItem: vi.fn() });
    vi.stubGlobal("sessionStorage", { removeItem: vi.fn() });
    const identity = {
      id: "a".repeat(32),
      room: "b".repeat(64),
      host: hostKey,
      seed: sodium.to_hex(sodium.randombytes_buf(32)),
      expires: 1,
      approved: true,
    };
    const transport = new PhoneTransport(identity, () => {});
    const internal = transport as unknown as {
      pace: SendPace;
      key: string;
      hostBox: Uint8Array;
      request: (method: string) => Promise<unknown>;
    };
    internal.key = "d".repeat(64);
    internal.hostBox = new Uint8Array(32);
    const previousPace = internal.pace;
    (previousPace as unknown as { tokens: number }).tokens = 0;
    vi.spyOn(internal, "request").mockResolvedValue({
      protocol: "kollab-phonelink/1",
      public_key: sodium.to_hex(sodium.crypto_box_keypair().publicKey),
      api_version: 1,
      min_client_api: 1,
    });
    try {
      await transport.connect();
      expect(internal.pace).not.toBe(previousPace);
      expect((internal.pace as unknown as { tokens: number }).tokens).toBeGreaterThan(0);
    } finally {
      transport.close();
    }
  });
});
