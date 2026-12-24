// An idle event stream must not delay the phone's other requests (#2021).
//
// A read on a response with nothing to send yet waits on the computer for up to 15
// seconds and holds a request slot the whole time. The phone app keeps several event
// streams open, so those reads go in a lane of their own once the computer says it
// admits them; a computer that does not say so keeps the two shared slots.
import sodium from "libsodium-wrappers";
import { afterEach, expect, it, vi } from "vitest";
import { PhoneTransport, RequestSlots } from "../src/phonelink/phone-transport";

type Packet = Record<string, unknown>;
type Lane = string | undefined;

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function transportWith(lanes: unknown) {
  await sodium.ready;
  vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
  const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
  const internal = transport as unknown as {
    packet: (packet: Packet, signal?: AbortSignal, lane?: Lane) => Promise<Packet>;
    slots: RequestSlots;
  };
  internal.slots.configure(lanes);
  vi.spyOn(transport, "connect").mockResolvedValue();
  return { transport, internal };
}

/** Lanes of the reads of one fetch whose reads are answered from `answers`, in order. */
async function readLanes(lanes: unknown, answers: Packet[]) {
  const { transport, internal } = await transportWith(lanes);
  const used: Lane[] = [];
  vi.spyOn(internal, "packet").mockImplementation(async (packet, _signal, lane) => {
    if (packet.op !== "read") return { ok: true };
    used.push(lane ?? "normal");
    return answers.shift() ?? { type: "end" };
  });
  try {
    const response = await transport.fetch("/sessions/one/events");
    await response.arrayBuffer();
    return used;
  } finally {
    transport.close();
  }
}

const eventStream = { type: "headers", status: 200, headers: [["content-type", "text/event-stream; charset=utf-8"]] };
const json = { type: "headers", status: 200, headers: [["content-type", "application/json"]] };
const data = { type: "data", data: "e30=" };
const wide = { normal: 4, stream: 12 };

it("reads an event stream in the stream lane once its headers are in", async () => {
  expect(await readLanes(wide, [eventStream, data, { type: "waiting" }, data]))
    .toEqual(["normal", "stream", "stream", "stream", "stream"]);
});

it("moves a read that had to wait into the stream lane", async () => {
  expect(await readLanes(wide, [{ type: "waiting" }, json, data]))
    .toEqual(["normal", "stream", "stream", "stream"]);
});

it("keeps an ordinary response in the normal lane", async () => {
  expect(await readLanes(wide, [json, data, data])).toEqual(["normal", "normal", "normal", "normal"]);
});

it("keeps every read in the normal lane for a computer that names no lanes", async () => {
  expect(await readLanes(undefined, [eventStream, data, { type: "waiting" }, data]))
    .toEqual(["normal", "normal", "normal", "normal", "normal"]);
});

it("admits a request while every stream read is waiting", async () => {
  const slots = new RequestSlots();
  slots.configure(wide);
  for (let i = 0; i < 12; i++) await slots.acquire("stream");
  let admitted = false;
  void slots.acquire("normal").then(() => { admitted = true; });
  await Promise.resolve();
  expect(admitted).toBe(true);
  expect(slots.limitFor("normal")).toBe(4);
  expect(slots.limitFor("call")).toBe(4);
});

it("ignores lanes it cannot trust and keeps two shared slots", () => {
  for (const lanes of [null, 4, { normal: 400, stream: 12 }, { normal: 4, stream: -1 }, { normal: "4", stream: 12 }, { normal: 1, stream: 12 }]) {
    const slots = new RequestSlots();
    slots.configure(lanes);
    expect([slots.limitFor("normal"), slots.limitFor("stream")]).toEqual([2, 0]);
  }
});
