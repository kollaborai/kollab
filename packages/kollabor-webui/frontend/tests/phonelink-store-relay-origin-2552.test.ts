import { afterEach, describe, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";
import { PhoneTransport } from "../src/phonelink/phone-transport";

const DIRECTORY = "https://relay.example/relay/v1/phone/";
const ORIGIN = "https://relay.example";
const PROTOCOL = "kollab-relay/1";
const NONCE = "a".repeat(64);
const IDENTITY = {
  id: "b".repeat(32),
  room: "c".repeat(64),
  host: "d".repeat(64),
  seed: "e".repeat(64),
  approved: true,
  expires: 4_102_444_800,
};

const transports: PhoneTransport[] = [];

afterEach(() => {
  for (const transport of transports.splice(0)) transport.close();
  vi.unstubAllGlobals();
});

function storage(directory: string | null) {
  return {
    getItem: (key: string) => key === "kollab.phone.directory" ? directory : null,
  };
}

async function openTransport(page: URL, directory: string | null) {
  await sodium.ready;
  vi.stubGlobal("location", {
    protocol: page.protocol,
    hostname: page.hostname,
    host: page.host,
    origin: page.protocol === "tauri:" ? "tauri://localhost" : page.origin,
  });
  vi.stubGlobal("localStorage", storage(directory));
  const transport = new PhoneTransport(IDENTITY, () => {});
  transports.push(transport);
  const pair = sodium.crypto_sign_seed_keypair(new Uint8Array(32).fill(7));
  const internal = transport as unknown as {
    hostBox: Uint8Array | null;
    key: string;
    signer: Uint8Array | null;
  };
  internal.hostBox = new Uint8Array(32);
  internal.key = sodium.to_hex(pair.publicKey);
  internal.signer = pair.privateKey;

  const urls: string[] = [];
  const sent: Record<string, unknown>[] = [];
  const inbound: Record<string, unknown>[] = [];
  let registered!: () => void;
  const registrationSent = new Promise<void>((resolve) => { registered = resolve; });
  let socket: FakeSocket | undefined;
  class FakeSocket {
    onmessage: ((event: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    onerror: (() => void) | null = null;
    readyState = 1;

    constructor(url: string) {
      socket = this;
      urls.push(url);
      queueMicrotask(() => this.frame({ type: "challenge", protocol: PROTOCOL, origin: ORIGIN, nonce: NONCE }));
    }

    send(raw: string) {
      const frame = JSON.parse(raw) as Record<string, unknown>;
      sent.push(frame);
      if (frame.type === "register") registered();
    }

    close() {
      this.readyState = 3;
      this.onclose?.({ code: 1000, reason: "" } as CloseEvent);
    }

    private frame(frame: Record<string, unknown>) {
      inbound.push(frame);
      this.onmessage?.({ data: JSON.stringify(frame) });
    }
  }
  Object.assign(FakeSocket, { OPEN: 1, CLOSING: 2, CLOSED: 3 });
  vi.stubGlobal("WebSocket", FakeSocket);
  const connection = transport.connect();
  void connection.catch(() => undefined);
  await Promise.race([registrationSent, connection]);
  return { transport, urls, sent, publicKey: pair.publicKey, socket, connection, inbound };
}

describe("store PhoneLink uses its saved relay origin (#2552)", () => {
  it("connects to the saved relay, validates its challenge, and signs that origin", async () => {
    const { urls, sent, publicKey, transport, connection } = await openTransport(
      new URL("tauri://localhost/index.html"),
      DIRECTORY,
    );

    expect(urls).toEqual(["wss://relay.example/relay/v1/phone/ws"]);
    expect(sent).toHaveLength(1);
    const registration = sent[0];
    expect(registration.type).toBe("register");
    const signed = [
      PROTOCOL,
      ORIGIN,
      NONCE,
      sodium.to_hex(publicKey),
      IDENTITY.room,
      registration.session,
    ].join("\n");
    expect(() => sodium.crypto_sign_verify_detached(
      sodium.from_hex(registration.signature as string),
      sodium.from_string(signed),
      publicKey,
    )).not.toThrow();
    transport.close();
    await connection.catch(() => undefined);
  });

  it("keeps using location.origin when the phone page is served by the relay", async () => {
    const { urls, sent, transport, connection } = await openTransport(
      new URL("https://relay.example/relay/v1/phone/"),
      null,
    );

    expect(urls).toEqual(["wss://relay.example/relay/v1/phone/ws"]);
    expect(sent[0]?.type).toBe("register");
    transport.close();
    await connection.catch(() => undefined);
  });

  it("fails clearly without a valid saved store directory and never dials localhost", async () => {
    await sodium.ready;
    vi.stubGlobal("location", {
      protocol: "tauri:",
      hostname: "localhost",
      host: "localhost",
      origin: "tauri://localhost",
    });
    vi.stubGlobal("localStorage", storage("http://relay.example/relay/v1/phone/"));
    const transport = new PhoneTransport(IDENTITY, () => {});
    transports.push(transport);
    (transport as unknown as { hostBox: Uint8Array | null }).hostBox = new Uint8Array(32);
    const urls: string[] = [];
    class FakeSocket {
      onmessage: ((event: { data: string }) => void) | null = null;
      onclose: ((event: CloseEvent) => void) | null = null;
      onerror: (() => void) | null = null;
      readyState = 1;

      constructor(url: string) {
        urls.push(url);
        queueMicrotask(() => this.frame({ type: "challenge", protocol: PROTOCOL, origin: ORIGIN, nonce: NONCE }));
      }

      send(raw: string) {
        const frame = JSON.parse(raw) as Record<string, unknown>;
        if (frame.type === "register") {
          queueMicrotask(() => {
            this.frame({ type: "registered", protocol: PROTOCOL, key: frame.key, session: frame.session });
            this.frame({ type: "peers", peers: [{ key: IDENTITY.host, session: "1".repeat(32) }] });
          });
        }
      }

      close() {
        this.readyState = 3;
        this.onclose?.({ code: 1000, reason: "" } as CloseEvent);
      }

      private frame(frame: Record<string, unknown>) {
        this.onmessage?.({ data: JSON.stringify(frame) });
      }
    }
    vi.stubGlobal("WebSocket", FakeSocket);

    const connection = transport.connect();
    await expect(connection).rejects.toThrow(/saved.*directory/i);
    expect(urls).toEqual([]);
  });
});
