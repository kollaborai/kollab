// A small phone request is one message, and its reply carries the response (#2033).
//
// Each message to the computer takes 130 to 250 ms through a relay. The phone used to
// send two for a request without a body and four for one with a body. With a computer
// that agrees to it, `start` carries the whole body and its reply is the first event.
import sodium from "libsodium-wrappers";
import { afterEach, expect, it, vi } from "vitest";
import { PhoneTransport } from "../src/phonelink/phone-transport";

type Packet = Record<string, unknown>;

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/** Runs one fetch against a computer that answers `start` and `read` from `answers`. */
async function exchange(oneMessage: boolean, init: RequestInit, answers: Packet[]) {
  await sodium.ready;
  vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
  const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
  const internal = transport as unknown as {
    packet: (packet: Packet) => Promise<Packet>;
    oneMessage: boolean;
    chunkSize: number;
  };
  internal.oneMessage = oneMessage;
  internal.chunkSize = 16 * 1024;
  vi.spyOn(transport, "connect").mockResolvedValue();
  const sent: Packet[] = [];
  vi.spyOn(internal, "packet").mockImplementation(async (packet) => {
    sent.push(packet);
    if (packet.op === "read" || (packet.op === "start" && packet.read === true))
      return answers.shift() ?? { type: "end" };
    return { ok: true };
  });
  try {
    const response = await transport.fetch("/sessions/echo", init);
    return { sent, status: response.status, text: await response.text() };
  } finally {
    transport.close();
  }
}

const done = (text: string) => ({
  type: "headers",
  status: 200,
  headers: [["content-type", "application/json"]],
  data: btoa(text),
  end: true,
});

it("sends a request without a body as one message", async () => {
  const { sent, status, text } = await exchange(true, {}, [done("{}")]);
  expect(sent.map((packet) => packet.op)).toEqual(["start"]);
  expect(sent[0]).toMatchObject({ read: true, size: 0 });
  expect(sent[0]).not.toHaveProperty("data");
  expect([status, text]).toEqual([200, "{}"]);
});

it("sends a small body inside that one message", async () => {
  const { sent, text } = await exchange(true, { method: "POST", body: "hello" }, [done('{"ok":1}')]);
  expect(sent.map((packet) => packet.op)).toEqual(["start"]);
  expect(sent[0]).toMatchObject({ read: true, size: 5, data: btoa("hello") });
  expect(text).toBe('{"ok":1}');
});

it("keeps reading when the one reply is not the end", async () => {
  const { sent, text } = await exchange(true, {}, [
    { type: "waiting" },
    { type: "headers", status: 200, headers: [] },
    { type: "data", data: btoa("ab") },
    { type: "data", data: btoa("cd"), end: true },
  ]);
  expect(sent.map((packet) => packet.op)).toEqual(["start", "read", "read", "read"]);
  expect(text).toBe("abcd");
});

it("uploads a larger body in the separate steps", async () => {
  const body = "x".repeat(20_000);
  const { sent } = await exchange(true, { method: "POST", body }, [done("{}")]);
  expect(sent.map((packet) => packet.op)).toEqual(["start", "write", "write", "run", "read"]);
  expect(sent[0]).not.toHaveProperty("read");
  expect(sent[0]).not.toHaveProperty("data");
});

it("keeps the separate steps with a computer that did not agree", async () => {
  const { sent } = await exchange(false, { method: "POST", body: "hello" }, [done("{}")]);
  expect(sent.map((packet) => packet.op)).toEqual(["start", "write", "run", "read"]);
  expect(sent[0]).not.toHaveProperty("read");
});
