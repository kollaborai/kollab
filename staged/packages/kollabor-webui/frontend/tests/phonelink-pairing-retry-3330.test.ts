import { afterEach, beforeEach, expect, it, vi } from "vitest";
import sodium from "libsodium-wrappers";

import { PhoneTransport } from "../src/phonelink/phone-transport";

// A relay that shows the computer and never answers for it, so the phone keeps waiting for approval.
let hostKey = "";
let sockets: FakeSocket[] = [];
class FakeSocket {
  static OPEN = 1;
  readyState = 1;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;

  constructor() {
    sockets.push(this);
    const peers = [{ key: hostKey, session: "1".repeat(32) }];
    queueMicrotask(() => this.onmessage?.({ data: JSON.stringify({ type: "peers", peers }) }));
  }

  send() {}

  close() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code: 1006 });
  }
}

let phone: PhoneTransport;
let state = "";
function waitForApproval(seconds: number) {
  const identity = {
    id: "a".repeat(32),
    room: "b".repeat(64),
    host: hostKey,
    seed: sodium.to_hex(sodium.randombytes_buf(32)),
    expires: Date.now() / 1000 + seconds,
    approved: false,
  };
  phone = new PhoneTransport(identity, (next) => { state = next; });
  void phone.connect().catch(() => {});
  return vi.waitFor(() => expect(state).toBe("approval"));
}

beforeEach(async () => {
  await sodium.ready;
  hostKey = sodium.to_hex(sodium.crypto_sign_keypair().publicKey);
  sockets = [];
  state = "";
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
  vi.stubGlobal("localStorage", { setItem: vi.fn() });
  vi.stubGlobal("sessionStorage", { removeItem: vi.fn() });
});

afterEach(() => {
  phone.close();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("reconnects a phone that waits for approval, as often as the connection drops (#3330)", async () => {
  await waitForApproval(300);
  for (const connections of [2, 3]) {
    sockets.at(-1)!.close();
    expect(state).toBe("offline");
    await vi.advanceTimersByTimeAsync(3000);
    await vi.waitFor(() => expect(state).toBe("approval"));
    expect(sockets).toHaveLength(connections);
  }
});

it("stops when the pairing link has expired", async () => {
  await waitForApproval(2);
  vi.setSystemTime(Date.now() + 3000);
  sockets[0]!.close();
  await vi.advanceTimersByTimeAsync(30_000);
  expect(sockets).toHaveLength(1);
});
