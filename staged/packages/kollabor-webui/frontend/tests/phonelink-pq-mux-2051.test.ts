// Tests for PhoneLink PQ hybrid crypto, KMX1 mux framing, MuxWebSocket, wake(),
// dead-socket pace protection, RequestSlots abort, and TerminalHttpSocket fixes (#2051-#2053, #2056).
import sodium from "libsodium-wrappers";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  FRAME_HTTP_RES_DATA,
  FRAME_HTTP_RES_HEAD,
  FRAME_PING,
  FRAME_PONG,
  FRAME_WS_CLOSE,
  FRAME_WS_MSG,
  FRAME_WS_OPEN,
  FRAME_WS_OPENED,
  MUX_FLAG_GZIP,
  MUX_MAGIC,
  MUX_MAX_BATCH_BYTES,
  MUX_MAX_DECOMPRESSED_BYTES,
  MuxOutboundPump,
  PRIORITY_BULK,
  PRIORITY_HIGH,
  SlidingReplayWindow,
  WS_MSG_TEXT,
  decodeHeadPayload,
  encodeHeadPayload,
  encodeWsClosePayload,
  encodeWsMsgPayload,
  mlkem768Keygen,
  openMuxPacket,
  sealMuxPacket,
  sessionKeysPQ,
} from "../src/phonelink/phone-mux";
import { MuxWebSocket, PhoneTransport, RequestSlots, SendPace } from "../src/phonelink/phone-transport";

const codeFetchMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/code-fetch", () => ({ codeFetch: codeFetchMock }));

import { createTerminalSocket } from "../src/components/terminal/terminal-http-socket";

afterEach(() => {
  codeFetchMock.mockReset();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("phone-mux codec, replay window, and PQ KDF (#2051, #2052)", () => {
  it("accepts out-of-order sequences within 512 and rejects duplicates and stale entries in O(1)", () => {
    const win = new SlidingReplayWindow(512);
    expect(win.accept(0)).toBe(true);
    expect(win.accept(0)).toBe(false);
    expect(win.accept(10)).toBe(true);
    expect(win.accept(4)).toBe(true);
    expect(win.accept(4)).toBe(false);
    expect(win.accept(512)).toBe(true);
    expect(win.accept(0)).toBe(false); // 512 behind highest -> expired
    expect(win.accept(1)).toBe(true); // 511 behind highest -> still inside window
    expect(win.accept(-1)).toBe(false);
  });

  it("seals and opens compressed KMX1 packets and rejects tampered MAC or gzip bombs", async () => {
    await sodium.ready;
    const key = sodium.randombytes_buf(32);
    const bigBody = new TextEncoder().encode("quantum-safe-payload ".repeat(200));
    const frame = {
      type: FRAME_HTTP_RES_HEAD,
      streamId: 3,
      payload: encodeHeadPayload({ st: 200, h: [["content-type", "text/plain"]], e: true }, bigBody),
    };
    const sealed = await sealMuxPacket(key, 9, [frame]);
    expect(sealed.subarray(0, 4)).toEqual(MUX_MAGIC);
    expect(sealed.byteLength).toBeLessThan(300); // compressed tightly

    const opened = await openMuxPacket(key, sealed);
    expect(opened.seq).toBe(9);
    expect(opened.frames).toHaveLength(1);
    const { meta, body } = decodeHeadPayload(opened.frames[0]!.payload);
    expect(meta.st).toBe(200);
    expect(body).toEqual(bigBody);

    // Tampered MAC fails closed.
    const bad = new Uint8Array(sealed);
    bad[bad.length - 1] ^= 0xff;
    await expect(openMuxPacket(key, bad)).rejects.toThrow();

    // Decompression bomb > 256 KiB fails closed.
    const bombRaw = new Uint8Array(MUX_MAX_DECOMPRESSED_BYTES + 4096).fill(0x41);
    const gzStream = new Response(bombRaw).body!.pipeThrough(new CompressionStream("gzip"));
    const bombGz = new Uint8Array(await new Response(gzStream).arrayBuffer());
    const plaintext = new Uint8Array(9 + bombGz.byteLength);
    new DataView(plaintext.buffer).setBigUint64(0, 1n, false);
    plaintext[8] = MUX_FLAG_GZIP;
    plaintext.set(bombGz, 9);
    const nonce = sodium.randombytes_buf(24);
    const ct = sodium.crypto_secretbox_easy(plaintext, nonce, key);
    const bombPacket = new Uint8Array(4 + 24 + ct.byteLength);
    bombPacket.set(MUX_MAGIC, 0);
    bombPacket.set(nonce, 4);
    bombPacket.set(ct, 28);
    await expect(openMuxPacket(key, bombPacket)).rejects.toThrow(/size limit/i);
  });

  it("generates valid ML-KEM-768 keys and rejects wrong-sized KDF inputs", async () => {
    await sodium.ready;
    const pair = mlkem768Keygen();
    expect(pair.publicKey.byteLength).toBe(1184);
    await expect(
      sessionKeysPQ(
        new Uint8Array(16), // wrong shared secret length
        new Uint8Array(32),
        "a".repeat(32),
        "b".repeat(32),
        new Uint8Array(32),
        new Uint8Array(32),
        pair.publicKey,
        new Uint8Array(1088),
      ),
    ).rejects.toThrow();
  });

  it("prioritizes HIGH frames ahead of BULK and packs within 34 KiB batches", async () => {
    await sodium.ready;
    const key = sodium.randombytes_buf(32);
    const pace = new SendPace();
    const pendingBatches: Array<Promise<Array<{ type: number; streamId: number }>>> = [];

    const pump = new MuxOutboundPump({
      key,
      maxBatch: MUX_MAX_BATCH_BYTES,
      pace,
      isOpen: () => true,
      sendCiphertext: (b64) => {
        expect(b64.length).toBeLessThan(48 * 1024);
        const raw = sodium.from_base64(b64, sodium.base64_variants.ORIGINAL);
        pendingBatches.push(
          openMuxPacket(key, raw).then(({ frames }) => frames.map((f) => ({ type: f.type, streamId: f.streamId }))),
        );
      },
      onError: () => {},
    });

    const bulk1 = { type: FRAME_HTTP_RES_DATA, streamId: 1, payload: new Uint8Array(20 * 1024) };
    const bulk2 = { type: FRAME_HTTP_RES_DATA, streamId: 1, payload: new Uint8Array(20 * 1024) };
    const ping = { type: FRAME_PING, streamId: 0, payload: new TextEncoder().encode("ping1234") };
    pump.enqueue(bulk1, PRIORITY_BULK);
    pump.enqueue(bulk2, PRIORITY_BULK);
    pump.enqueue(ping, PRIORITY_HIGH);

    await vi.waitFor(() => expect(pendingBatches.length).toBe(2));
    const batches = await Promise.all(pendingBatches);
    expect(batches[0]![0]).toEqual({ type: FRAME_PING, streamId: 0 });
    expect(batches[0]![1]).toEqual({ type: FRAME_HTTP_RES_DATA, streamId: 1 });
    expect(batches[1]).toEqual([{ type: FRAME_HTTP_RES_DATA, streamId: 1 }]);
    pump.close();
  });
});

describe("PhoneTransport wake(), pace hygiene, slots abort, and MuxWebSocket (#2053, #2056)", () => {
  it("aborts queued RequestSlots waiters without leaking or consuming slots", async () => {
    const slots = new RequestSlots();
    await slots.acquire("normal");
    await slots.acquire("normal");
    const ac = new AbortController();
    const waiting = slots.acquire("normal", ac.signal);
    ac.abort(new DOMException("cancelled", "AbortError"));
    await expect(waiting).rejects.toThrow("cancelled");
    slots.release("normal");
    // Slot must immediately admit the next caller.
    let admitted = false;
    await slots.acquire("normal").then(() => {
      admitted = true;
    });
    expect(admitted).toBe(true);
  });

  it("does not consume SendPace tokens when the socket is already closed", async () => {
    await sodium.ready;
    vi.stubGlobal("WebSocket", { OPEN: 1, CLOSED: 3 });
    vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
    const transport = new PhoneTransport({ host: "a".repeat(64) } as ConstructorParameters<typeof PhoneTransport>[0], () => {});
    const internal = transport as unknown as {
      socket: { readyState: number; send: () => void; close: () => void };
      hostBox: Uint8Array;
      pace: SendPace;
      send: (kind: string, payload: Record<string, unknown>, id: string) => Promise<void>;
    };
    const nextSpy = vi.spyOn(internal.pace, "next");
    internal.hostBox = sodium.randombytes_buf(32);
    internal.socket = { readyState: 3, send: () => {}, close: () => {} };
    await expect(internal.send("request", {}, "0".repeat(32))).rejects.toThrow();
    expect(nextSpy).not.toHaveBeenCalled();
    transport.close();
  });

  it("routes legacy terminal long-polls into the stream lane immediately", async () => {
    await sodium.ready;
    vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));
    const transport = new PhoneTransport({} as ConstructorParameters<typeof PhoneTransport>[0], () => {});
    const internal = transport as unknown as {
      packet: (packet: Record<string, unknown>, signal?: AbortSignal, lane?: string) => Promise<Record<string, unknown>>;
      slots: RequestSlots;
    };
    internal.slots.configure({ normal: 4, stream: 12 });
    vi.spyOn(transport, "connect").mockResolvedValue();
    const lanes: string[] = [];
    vi.spyOn(internal, "packet").mockImplementation(async (pkt, _sig, lane) => {
      if (pkt.op === "read") {
        lanes.push(lane ?? "normal");
        return lanes.length === 1
          ? { type: "headers", status: 200, headers: [["content-type", "application/json"]], data: btoa("{}"), end: true }
          : { type: "end" };
      }
      return { ok: true };
    });
    const res = await transport.fetch("/sessions/s1/code/terminal/links/lnk1/poll", { method: "POST", body: "{}" });
    await res.text();
    expect(lanes).toEqual(["stream"]);
    transport.close();
  });

  it("wake() cancels pending 3s retry timer immediately and probes half-open mux sockets", async () => {
    await sodium.ready;
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", { OPEN: 1, CLOSING: 2, CLOSED: 3 });
    const transport = new PhoneTransport(
      { id: "1".repeat(32), room: "2".repeat(64), host: "3".repeat(64), expires: 9999999999, approved: true },
      () => {},
    );
    const connectSpy = vi.spyOn(transport, "connect").mockResolvedValue();
    const internal = transport as unknown as {
      retry: ReturnType<typeof setTimeout> | null;
      socket: { readyState: number; close: ReturnType<typeof vi.fn> } | null;
      mux: boolean;
      muxPump: { enqueue: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> } | null;
      handleMuxFrame: (frame: { type: number; streamId: number; payload: Uint8Array }) => void;
    };

    // Case 1: pending 3s retry timer -> wake() cancels and connects immediately.
    internal.retry = setTimeout(() => {}, 3000);
    transport.wake();
    await Promise.resolve();
    await Promise.resolve();
    expect(internal.retry).toBeNull();
    expect(connectSpy).toHaveBeenCalledTimes(1);

    // Case 2: open mux socket with unanswered PING -> closes after 2500 ms.
    const closeMock = vi.fn();
    const enqueueMock = vi.fn();
    internal.socket = { readyState: 1, close: closeMock };
    internal.mux = true;
    internal.muxPump = { enqueue: enqueueMock, close: vi.fn() };
    transport.wake();
    expect(enqueueMock).toHaveBeenCalledWith(
      expect.objectContaining({ type: FRAME_PING, streamId: 0 }),
      PRIORITY_HIGH,
    );
    // Answering with matching PONG cancels the disconnect timer.
    const sentPingPayload = enqueueMock.mock.calls[0]![0].payload as Uint8Array;
    internal.handleMuxFrame({ type: FRAME_PONG, streamId: 0, payload: sentPingPayload });
    await vi.advanceTimersByTimeAsync(3000);
    expect(closeMock).not.toHaveBeenCalled();

    // Unanswered PING triggers immediate socket close at 2500 ms.
    transport.wake();
    await vi.advanceTimersByTimeAsync(2500);
    expect(closeMock).toHaveBeenCalledTimes(1);
    transport.close();
  });

  it("installFetch installs MuxWebSocket for /engine/* and tunnels WS_OPEN/OPENED/MSG/CLOSE", async () => {
    await sodium.ready;
    const origFetch = vi.fn();
    class FakeNativeWs {
      constructor(readonly url: string) {}
    }
    const win: Record<string, unknown> = { fetch: origFetch, WebSocket: FakeNativeWs };
    vi.stubGlobal("window", win);
    vi.stubGlobal("location", new URL("https://relay.example/relay/v1/phone/"));

    const transport = new PhoneTransport(
      { id: "1".repeat(32), room: "2".repeat(64), host: "3".repeat(64), expires: 9999999999, approved: true },
      () => {},
    );
    vi.spyOn(transport, "connect").mockResolvedValue();
    const sentFrames: Array<{ type: number; streamId: number; payload: Uint8Array }> = [];
    const internal = transport as unknown as {
      mux: boolean;
      muxPump: { enqueue: (f: { type: number; streamId: number; payload: Uint8Array }) => void; close: () => void };
      handleMuxFrame: (frame: { type: number; streamId: number; payload: Uint8Array }) => void;
    };
    internal.mux = true;
    internal.muxPump = { enqueue: (f) => sentFrames.push(f), close: () => {} };

    const uninstall = transport.installFetch();
    expect(win.__KOLLAB_PHONE_WS__).toBe(true);
    // In browsers window === globalThis; mirror the installed shim onto globalThis in Node tests.
    vi.stubGlobal("WebSocket", win.WebSocket);

    // createTerminalSocket now picks the shimmed WebSocket (MuxWebSocket), not TerminalHttpSocket!
    const ws = createTerminalSocket("wss://relay.example/engine/sessions/s1/code/terminal", "s1");
    expect(ws).toBeInstanceOf(MuxWebSocket);

    const onOpen = vi.fn();
    const onMessage = vi.fn();
    const onClose = vi.fn();
    ws.onopen = onOpen;
    ws.onmessage = onMessage;
    ws.onclose = onClose;

    await vi.waitFor(() => expect(sentFrames.some((f) => f.type === FRAME_WS_OPEN)).toBe(true));
    const openFrame = sentFrames.find((f) => f.type === FRAME_WS_OPEN)!;
    expect(JSON.parse(new TextDecoder().decode(openFrame.payload))).toEqual({ p: "/sessions/s1/code/terminal" });

    // Simulate host WS_OPENED + WS_MSG + client send + WS_CLOSE.
    internal.handleMuxFrame({ type: FRAME_WS_OPENED, streamId: openFrame.streamId, payload: new Uint8Array() });
    expect(onOpen).toHaveBeenCalledTimes(1);
    ws.send(JSON.stringify({ type: "open", cols: 80, rows: 24 }));
    expect(sentFrames.some((f) => f.type === FRAME_WS_MSG)).toBe(true);

    internal.handleMuxFrame({
      type: FRAME_WS_MSG,
      streamId: openFrame.streamId,
      payload: encodeWsMsgPayload(WS_MSG_TEXT, new TextEncoder().encode('{"type":"ready"}'), true),
    });
    expect(onMessage).toHaveBeenCalledWith(expect.objectContaining({ data: '{"type":"ready"}' }));

    internal.handleMuxFrame({
      type: FRAME_WS_CLOSE,
      streamId: openFrame.streamId,
      payload: encodeWsClosePayload(1000, "done"),
    });
    expect(onClose).toHaveBeenCalledTimes(1);

    uninstall();
    expect(win.WebSocket).toBe(FakeNativeWs);
    expect(win.__KOLLAB_PHONE_WS__).toBeUndefined();
    transport.close();
  });
});
