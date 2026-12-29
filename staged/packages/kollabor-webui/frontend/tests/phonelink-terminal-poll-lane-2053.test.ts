// A phone terminal's poll must not hold one of the phone's normal request slots (#2053).
//
// The terminal on the phone reads its output with a POST .../terminal/links/<link>/poll that
// the computer holds for up to ten seconds when the shell is quiet. Two open terminal tabs
// held two of the four normal slots that way, so every other page waited behind them.
import sodium from "libsodium-wrappers";
import { afterEach, expect, it, vi } from "vitest";
import { PhoneTransport, RequestSlots } from "../src/phonelink/phone-transport";

type Packet = Record<string, unknown>;
type Lane = string | undefined;

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const POLL = "/sessions/one/code/terminal/links/abc/poll";
const json = { type: "headers", status: 200, headers: [["content-type", "application/json"]], data: "e30=", end: true };

/** Lane of every packet one fetch sends. */
async function lanes(path: string, lanesReply: unknown, oneMessage: boolean) {
  await sodium.ready;
  vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
  const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
  const internal = transport as unknown as {
    packet: (packet: Packet, signal?: AbortSignal, lane?: Lane) => Promise<Packet>;
    slots: RequestSlots;
    oneMessage: boolean;
  };
  internal.slots.configure(lanesReply);
  internal.oneMessage = oneMessage;
  vi.spyOn(transport, "connect").mockResolvedValue();
  const used: string[] = [];
  vi.spyOn(internal, "packet").mockImplementation(async (packet, _signal, lane) => {
    used.push(`${packet.op}:${lane ?? "normal"}`);
    if (packet.op === "read" || packet.read === true) return json;
    return { ok: true };
  });
  try {
    const response = await transport.fetch(path, { method: "POST", body: JSON.stringify({ ack: 3 }) });
    await response.arrayBuffer();
    return used;
  } finally {
    transport.close();
  }
}

const wide = { normal: 4, stream: 12 };

it("sends a one-message terminal poll in the stream lane", async () => {
  expect(await lanes(POLL, wide, true)).toEqual(["start:stream"]);
});

it("reads a multi-message terminal poll in the stream lane", async () => {
  expect(await lanes(POLL, wide, false)).toEqual(["start:normal", "write:normal", "run:normal", "read:stream"]);
});

it("keeps other small requests in the normal lane", async () => {
  expect(await lanes("/sessions/one/code/terminal/links/abc/messages", wide, true)).toEqual(["start:normal"]);
});

it("keeps a terminal poll in the normal lane for a computer that names no lanes", async () => {
  expect(await lanes(POLL, undefined, true)).toEqual(["start:normal"]);
});
