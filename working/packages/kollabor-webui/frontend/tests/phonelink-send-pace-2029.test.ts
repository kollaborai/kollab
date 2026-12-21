// The phone sends a burst at once and never outruns the relay (#2029).
//
// The relay admits 20 messages at once from a connection and 10 a second after that; it
// closes a connection that goes over. The phone used to space every message 130 ms
// apart, so a tap after a quiet minute still trickled out one message at a time.
import sodium from "libsodium-wrappers";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PhoneTransport } from "../src/phonelink/phone-transport";

const RELAY_BURST = 20;
const RELAY_PER_SECOND = 10;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance", "Date"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function sender() {
  await sodium.ready;
  vi.stubGlobal("WebSocket", { OPEN: 1 });
  vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
  const transport = new PhoneTransport({ host: "a".repeat(64) } as ConstructorParameters<typeof PhoneTransport>[0], () => {});
  const times: number[] = [];
  const internal = transport as unknown as {
    socket: unknown;
    hostBox: Uint8Array;
    send: (kind: string, payload: Record<string, unknown>, id: string) => Promise<void>;
  };
  internal.socket = { readyState: 1, send: () => times.push(performance.now()), close() {} };
  internal.hostBox = sodium.randombytes_buf(32);
  const send = (count: number) =>
    Array.from({ length: count }, (_, i) => internal.send("request", { n: i }, String(i).padStart(32, "0")));
  return { times, send };
}

/** How many of these send times the relay would refuse, by its own rule. */
function refusedByRelay(times: number[]) {
  let tokens = RELAY_BURST - 1; // the frame that registers the connection took one
  let last = times[0] ?? 0;
  let refused = 0;
  for (const at of times) {
    tokens = Math.min(RELAY_BURST, tokens + ((at - last) / 1000) * RELAY_PER_SECOND);
    last = at;
    if (tokens < 1) refused += 1;
    else tokens -= 1;
  }
  return refused;
}

it("sends the messages of one tap at once after a quiet spell", async () => {
  const { times, send } = await sender();
  await vi.advanceTimersByTimeAsync(60_000);
  const sent = send(10);
  await vi.advanceTimersByTimeAsync(5);
  expect(times).toHaveLength(10);
  await Promise.all(sent);
});

it("never outruns the relay, however much is queued", async () => {
  const { times, send } = await sender();
  const sent = send(200);
  await vi.advanceTimersByTimeAsync(60_000);
  await Promise.all(sent);
  expect(times).toHaveLength(200);
  expect(refusedByRelay(times)).toBe(0);
  // Not slower than the old fixed gap either: 200 messages took 26 seconds.
  expect(times.at(-1)! - times[0]).toBeLessThanOrEqual(26_000);
});

it("has a burst again after it went quiet", async () => {
  const { times, send } = await sender();
  await Promise.all([Promise.all(send(60)), vi.advanceTimersByTimeAsync(30_000)]);
  await vi.advanceTimersByTimeAsync(10_000);
  const before = times.length;
  const sent = send(8);
  await vi.advanceTimersByTimeAsync(5);
  expect(times.length - before).toBe(8);
  await Promise.all(sent);
  expect(refusedByRelay(times)).toBe(0);
});
