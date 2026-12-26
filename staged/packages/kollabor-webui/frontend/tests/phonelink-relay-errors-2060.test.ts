import { expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";

import { PhoneTransport } from "../src/phonelink/phone-transport";

it("closes an established PhoneLink socket on an untracked relay rejection", async () => {
  await sodium.ready;
  const host = sodium.crypto_sign_keypair();
  const hostKey = sodium.to_hex(host.publicKey);
  const sockets: FakeSocket[] = [];
  class FakeSocket {
    static OPEN = 1;
    readyState = 1;
    onmessage: ((event: { data: string }) => void) | null = null;
    onclose: ((event: { code: number }) => void) | null = null;

    constructor() {
      sockets.push(this);
      queueMicrotask(() => this.emit([{ key: hostKey, session: "1".repeat(32) }]));
    }

    frame(frame: unknown) {
      this.onmessage?.({ data: JSON.stringify(frame) });
    }

    emit(peers: unknown[]) {
      this.frame({ type: "peers", peers });
    }

    close() {
      if (this.readyState === 1) this.readyState = 2;
    }

    finishClose() {
      this.readyState = 3;
      this.onclose?.({ code: 1000 });
    }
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
    request: (method: string) => Promise<unknown>;
  };
  vi.spyOn(internal, "request").mockImplementation(async (method) =>
    method === "phone_session"
      ? {
          protocol: "kollab-phonelink/1",
          public_key: sodium.to_hex(sodium.crypto_box_keypair().publicKey),
          api_version: 1,
        }
      : { accepted: true },
  );

  try {
    await transport.connect();
    expect(sockets).toHaveLength(1);
    sockets[0]!.frame({
      type: "error",
      code: "rate_limited",
      id: "c".repeat(32),
    });
    expect(sockets[0]!.readyState).toBe(2);
  } finally {
    transport.close();
    sockets[0]?.finishClose();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
});
