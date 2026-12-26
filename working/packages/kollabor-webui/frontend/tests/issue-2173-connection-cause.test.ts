import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";
import { HOST_MISSING_GRACE_MS, PhoneTransport } from "../src/phonelink/phone-transport";

const RELAY = "https://relay.example.com";
const HOST = "d".repeat(64);
const PAIRED = { id: "b".repeat(32), room: "c".repeat(64), host: HOST, seed: "e".repeat(64), approved: true, expires: 4_102_444_800 };

let IDENTITY = PAIRED;

/** A relay in the page: each test says how far a try gets. */
class Relay {
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static urls: string[] = [];
  static last: Relay;
  static reachable = true;
  static computer = true;
  static slow = 0;
  static dropped = (_: Error) => {};
  readyState = 0;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number; reason: string }) => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(url: string) {
    Relay.urls.push(url);
    Relay.last = this;
    const answer = Relay.slow ? (run: () => void) => setTimeout(run, Relay.slow) : queueMicrotask;
    answer(() => {
      if (!Relay.reachable) return this.onerror?.();
      this.readyState = 1;
      this.frame({ type: "challenge", protocol: "kollab-relay/1", origin: RELAY, nonce: "a".repeat(64) });
    });
  }
  send(raw: string) {
    if (JSON.parse(raw).type === "register") this.peers();
  }
  close() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    Relay.dropped(new Error("closed")); // a request that waits ends with its connection
    this.onclose?.({ code: 1000, reason: "" });
  }
  peers() {
    this.frame({ type: "peers", peers: Relay.computer ? [{ key: HOST, session: "f".repeat(32) }] : [] });
  }
  private frame(frame: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }
}

describe("the phone knows who did not answer (#2173)", () => {
  let transport: PhoneTransport;
  const states: string[] = [];
  const answer = vi.fn();

  beforeEach(async () => {
    await sodium.ready;
    vi.useFakeTimers();
    Object.assign(Relay, { urls: [], reachable: true, computer: true, slow: 0 });
    IDENTITY = { ...PAIRED };
    vi.stubGlobal("WebSocket", Relay);
    vi.stubGlobal("location", { protocol: "tauri:", hostname: "localhost", host: "localhost", origin: "tauri://localhost" });
    vi.stubGlobal("localStorage", { getItem: (key: string) => key === "kollab.phone.directory" ? `${RELAY}/relay/v1/phone/` : null });
    states.length = 0;
    transport = new PhoneTransport(IDENTITY, (state) => states.push(state));
    // The handshake with the computer is another test's subject: here it answers, or it does not.
    answer.mockReset().mockImplementation(() => new Promise((_, reject) => { Relay.dropped = reject; }));
    const pair = sodium.crypto_sign_seed_keypair(new Uint8Array(32).fill(7));
    Object.assign(transport, { request: answer, hostBox: new Uint8Array(32), key: sodium.to_hex(pair.publicKey), signer: pair.privateKey });
  });
  afterEach(() => {
    transport.close();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  const start = () => void transport.connect().catch(() => undefined);

  it("names the relay when it cannot be reached, and stays with that relay", async () => {
    Relay.reachable = false;
    start();
    await vi.waitFor(() => expect(states).toContain("offline"));
    expect([transport.trouble, transport.relayHost]).toEqual(["relay", "relay.example.com"]);

    for (const tries of [2, 3]) {
      await vi.advanceTimersByTimeAsync(3_000);
      await vi.waitFor(() => expect(Relay.urls).toHaveLength(tries));
    }
    expect(new Set(Relay.urls)).toEqual(new Set(["wss://relay.example.com/relay/v1/phone/ws"]));
    expect(transport.trouble).toBe("relay");
  });

  it("names the computer when the relay answers without it", async () => {
    Relay.computer = false;
    start();
    await vi.waitFor(() => expect(states).toContain("offline"));
    expect(transport.trouble).toBe("computer");
  });

  it("names the computer when it is there and says nothing", async () => {
    answer.mockRejectedValue(new Error("no answer"));
    start();
    await vi.waitFor(() => expect(states).toContain("offline"));
    expect(transport.trouble).toBe("computer");
  });

  it("names the pairing when it does not even get to a relay", async () => {
    vi.stubGlobal("localStorage", { getItem: () => null });
    await expect(transport.connect()).rejects.toThrow("saved relay directory");
    expect([transport.trouble, Relay.urls]).toEqual(["pairing", []]);
  });

  it.each([["while it tries", 1_000], ["between two tries", 0]])("says that the pairing code expired %s", async (_when, slow) => {
    Object.assign(Relay, { reachable: false, slow });
    IDENTITY.approved = false;
    start();
    await vi.waitFor(() => expect(Relay.urls).toHaveLength(1)); // the keys take real time
    IDENTITY.expires = Date.now() / 1000 + 0.5;
    await vi.advanceTimersByTimeAsync(4_000);
    await vi.waitFor(() => expect([states.at(-1), transport.trouble]).toEqual(["offline", "expired"]));
    expect(Relay.urls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(Relay.urls).toHaveLength(1);
  });

  it("goes from the relay to the computer to nobody while they come back", async () => {
    Relay.reachable = false;
    start();
    await vi.waitFor(() => expect(transport.trouble).toBe("relay"));

    Object.assign(Relay, { reachable: true, computer: false });
    await vi.advanceTimersByTimeAsync(3_000);
    await vi.waitFor(() => expect(transport.trouble).toBe("computer"));

    Relay.computer = true;
    await vi.advanceTimersByTimeAsync(3_000);
    await vi.waitFor(() => expect(answer).toHaveBeenCalled());
    expect(transport.trouble).toBeNull();
  });

  it("blames nobody when a working connection drops, and the computer after it was gone for a while", async () => {
    start();
    await vi.waitFor(() => expect(answer).toHaveBeenCalled());
    Relay.last.close();
    expect([states.at(-1), transport.trouble]).toEqual(["offline", null]);

    await vi.advanceTimersByTimeAsync(3_000);
    await vi.waitFor(() => expect(answer).toHaveBeenCalledTimes(2));
    Relay.computer = false;
    Relay.last.peers();
    expect(transport.trouble).toBeNull();
    await vi.advanceTimersByTimeAsync(HOST_MISSING_GRACE_MS);
    expect([states.at(-1), transport.trouble]).toEqual(["offline", "computer"]);
  });
});
