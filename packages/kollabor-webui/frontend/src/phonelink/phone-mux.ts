import { ml_kem768 } from "@noble/post-quantum/ml-kem.js";
import sodium from "libsodium-wrappers";

import { supportsPhoneFrameCompression } from "./phone-frame.ts";

export const MUX_MAGIC = new Uint8Array([0x4b, 0x4d, 0x58, 0x31]); // "KMX1"
export const PQ_KEM = "ml-kem-768";
export const MLKEM768_PK_BYTES = 1184;
export const MLKEM768_CT_BYTES = 1088;
export const MLKEM768_SS_BYTES = 32;
export const X25519_KEY_BYTES = 32;

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder();

export const PQ_KEY_DOMAIN = textEncoder.encode("kollab-phonelink/1:x25519-mlkem768\n");
const PQ_KEY_INFO = concat(PQ_KEY_DOMAIN, textEncoder.encode("session keys\n"));

// 34 KiB raw batch + 53 B KMX1 framing/nonce/MAC -> <= 46,492 base64 chars,
// staying safely below the relay's 48 KiB cross-worker backplane cap.
export const MUX_MAX_BATCH_BYTES = 34 * 1024;
export const MUX_MAX_CHUNK_BYTES = 32 * 1024;
export const MUX_MAX_DECOMPRESSED_BYTES = 256 * 1024;
export const MUX_COMPRESSION_THRESHOLD = 256;
export const MUX_INITIAL_WINDOW = 256 * 1024;
export const MUX_WINDOW_REFILL = 128 * 1024;
const MUX_MAX_QUEUED_BYTES = 24 * 1024 * 1024;
export const WS_MAX_MESSAGE_BYTES = 1024 * 1024;

export const MUX_FLAG_GZIP = 0x01;

export const FRAME_HTTP_REQ = 0x01;
export const FRAME_HTTP_REQ_BODY = 0x02;
export const FRAME_HTTP_RES_HEAD = 0x03;
export const FRAME_HTTP_RES_DATA = 0x04;
export const FRAME_STREAM_RESET = 0x05;
export const FRAME_WINDOW_UPDATE = 0x06;
export const FRAME_WS_OPEN = 0x07;
export const FRAME_WS_OPENED = 0x08;
export const FRAME_WS_MSG = 0x09;
export const FRAME_WS_CLOSE = 0x0a;
export const FRAME_CALL_REQ = 0x0b;
export const FRAME_CALL_RES = 0x0c;
export const FRAME_DIAG = 0x0d;
export const FRAME_PING = 0x0e;
export const FRAME_PONG = 0x0f;

export const WS_MSG_TEXT = 1;
export const WS_MSG_BINARY = 2;
export const WS_MSG_FIN = 0x80;

export const PRIORITY_HIGH = 0;
export const PRIORITY_NORMAL = 1;
export const PRIORITY_BULK = 2;

export type MuxFrame = {
  type: number;
  streamId: number;
  payload: Uint8Array;
};

function concat(...parts: Uint8Array[]): Uint8Array {
  let total = 0;
  for (const part of parts) total += part.byteLength;
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.byteLength;
  }
  return out;
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer as ArrayBuffer;
}

async function sha256(bytes: Uint8Array): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", toArrayBuffer(bytes)));
}

async function gzipBytes(bytes: Uint8Array): Promise<Uint8Array> {
  const source = new Response(toArrayBuffer(bytes)).body;
  if (!source) throw new Error("Compression stream unavailable.");
  const stream = source.pipeThrough(new CompressionStream("gzip"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

async function gunzipBounded(bytes: Uint8Array, limit: number): Promise<Uint8Array> {
  const source = new Response(toArrayBuffer(bytes)).body;
  if (!source) throw new Error("Decompression stream unavailable.");
  const reader = source.pipeThrough(new DecompressionStream("gzip")).getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > limit) {
        await reader.cancel();
        throw new Error("Decompressed KMX1 batch exceeds size limit.");
      }
      chunks.push(value);
    }
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  }
  return concat(...chunks);
}

export function isKmxPacket(bytes: Uint8Array): boolean {
  return (
    bytes.byteLength >= 4 &&
    bytes[0] === MUX_MAGIC[0] &&
    bytes[1] === MUX_MAGIC[1] &&
    bytes[2] === MUX_MAGIC[2] &&
    bytes[3] === MUX_MAGIC[3]
  );
}

/** O(1) 512-entry sliding-window replay filter using a 512-bit BigInt mask. */
export class SlidingReplayWindow {
  private readonly width: number;
  private readonly mask: bigint;
  private highest = -1;
  private bitmap = 0n;

  constructor(width = 512) {
    this.width = width;
    this.mask = (1n << BigInt(width)) - 1n;
  }

  accept(sequence: unknown): boolean {
    if (typeof sequence !== "number" || !Number.isSafeInteger(sequence) || sequence < 0) {
      return false;
    }
    if (this.highest < 0) {
      this.highest = sequence;
      this.bitmap = 1n;
      return true;
    }
    if (sequence > this.highest) {
      const shift = sequence - this.highest;
      this.bitmap =
        shift >= this.width
          ? 1n
          : ((this.bitmap << BigInt(shift)) | 1n) & this.mask;
      this.highest = sequence;
      return true;
    }
    const delta = this.highest - sequence;
    if (delta >= this.width) return false;
    const bit = 1n << BigInt(delta);
    if ((this.bitmap & bit) !== 0n) return false;
    this.bitmap |= bit;
    return true;
  }
}

export async function muxCryptoReady(): Promise<void> {
  await sodium.ready;
}

export function mlkem768Keygen(): { publicKey: Uint8Array; secretKey: Uint8Array } {
  const pair = ml_kem768.keygen();
  if (pair.publicKey.byteLength !== MLKEM768_PK_BYTES) {
    throw new Error("Unexpected ML-KEM-768 public key length.");
  }
  return pair;
}

export function mlkem768Decapsulate(ciphertext: Uint8Array, secretKey: Uint8Array): Uint8Array {
  if (ciphertext.byteLength !== MLKEM768_CT_BYTES) {
    throw new Error("Invalid ML-KEM-768 ciphertext length.");
  }
  const shared = ml_kem768.decapsulate(ciphertext, secretKey);
  if (shared.byteLength !== MLKEM768_SS_BYTES) {
    throw new Error("Invalid ML-KEM-768 shared secret length.");
  }
  return shared;
}

export async function sessionKeysPQ(
  pqShared: Uint8Array,
  x25519Shared: Uint8Array,
  hostSessionHex: string,
  phoneSessionHex: string,
  hostX25519Pk: Uint8Array,
  phoneX25519Pk: Uint8Array,
  pqPk: Uint8Array,
  pqCt: Uint8Array,
): Promise<{ outgoing: Uint8Array; incoming: Uint8Array }> {
  if (
    pqShared.byteLength !== MLKEM768_SS_BYTES ||
    x25519Shared.byteLength !== X25519_KEY_BYTES ||
    hostX25519Pk.byteLength !== X25519_KEY_BYTES ||
    phoneX25519Pk.byteLength !== X25519_KEY_BYTES ||
    pqPk.byteLength !== MLKEM768_PK_BYTES ||
    pqCt.byteLength !== MLKEM768_CT_BYTES
  ) {
    throw new Error("Invalid hybrid post-quantum key derivation inputs.");
  }
  const hostSession = sodium.from_hex(hostSessionHex);
  const phoneSession = sodium.from_hex(phoneSessionHex);
  if (hostSession.byteLength !== 16 || phoneSession.byteLength !== 16) {
    throw new Error("Invalid PhoneLink relay session binding.");
  }
  const transcript = await sha256(
    concat(
      PQ_KEY_DOMAIN,
      hostSession,
      phoneSession,
      hostX25519Pk,
      phoneX25519Pk,
      pqPk,
      pqCt,
    ),
  );
  const ikm = toArrayBuffer(concat(pqShared, x25519Shared));
  try {
    const key = await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]);
    const keys = new Uint8Array(await crypto.subtle.deriveBits({
      name: "HKDF",
      hash: "SHA-256",
      salt: toArrayBuffer(transcript),
      info: toArrayBuffer(PQ_KEY_INFO),
    }, key, 512));
    return { outgoing: keys.subarray(0, 32), incoming: keys.subarray(32) };
  } finally {
    new Uint8Array(ikm).fill(0);
  }
}

export function encodeSubframes(frames: MuxFrame[]): Uint8Array {
  let total = 0;
  for (const frame of frames) {
    if (frame.type < FRAME_HTTP_REQ || frame.type > FRAME_PONG) {
      throw new Error(`Unknown mux frame type: ${frame.type}`);
    }
    total += 9 + frame.payload.byteLength;
  }
  const out = new Uint8Array(total);
  const view = new DataView(out.buffer);
  let offset = 0;
  for (const frame of frames) {
    view.setUint8(offset, frame.type);
    view.setUint32(offset + 1, frame.streamId >>> 0, false);
    view.setUint32(offset + 5, frame.payload.byteLength >>> 0, false);
    out.set(frame.payload, offset + 9);
    offset += 9 + frame.payload.byteLength;
  }
  return out;
}

export function decodeSubframes(data: Uint8Array): MuxFrame[] {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const frames: MuxFrame[] = [];
  let offset = 0;
  while (offset < data.byteLength) {
    if (data.byteLength - offset < 9) throw new Error("Truncated mux subframe header.");
    const type = view.getUint8(offset);
    const streamId = view.getUint32(offset + 1, false);
    const length = view.getUint32(offset + 5, false);
    offset += 9;
    if (type < FRAME_HTTP_REQ || type > FRAME_PONG) {
      throw new Error(`Unsupported mux frame type: ${type}`);
    }
    if (length > data.byteLength - offset) throw new Error("Truncated mux subframe payload.");
    const payload = data.subarray(offset, offset + length);
    offset += length;
    frames.push({ type, streamId, payload });
  }
  return frames;
}

export function encodeHeadPayload(meta: Record<string, unknown>, body?: Uint8Array): Uint8Array {
  const metaBytes = textEncoder.encode(JSON.stringify(meta));
  const bodyBytes = body ?? new Uint8Array(0);
  const out = new Uint8Array(4 + metaBytes.byteLength + bodyBytes.byteLength);
  new DataView(out.buffer).setUint32(0, metaBytes.byteLength, false);
  out.set(metaBytes, 4);
  if (bodyBytes.byteLength) out.set(bodyBytes, 4 + metaBytes.byteLength);
  return out;
}

export function decodeHeadPayload(payload: Uint8Array): { meta: Record<string, unknown>; body: Uint8Array } {
  if (payload.byteLength < 4) throw new Error("Truncated mux head metadata length.");
  const metaLen = new DataView(payload.buffer, payload.byteOffset, 4).getUint32(0, false);
  if (metaLen > payload.byteLength - 4) throw new Error("Truncated mux head metadata.");
  const meta = JSON.parse(textDecoder.decode(payload.subarray(4, 4 + metaLen)));
  if (!meta || typeof meta !== "object" || Array.isArray(meta)) {
    throw new Error("Mux head metadata must be a JSON object.");
  }
  return { meta: meta as Record<string, unknown>, body: payload.subarray(4 + metaLen) };
}

export function encodeDataPayload(data: Uint8Array, end: boolean): Uint8Array {
  const out = new Uint8Array(1 + data.byteLength);
  out[0] = end ? 1 : 0;
  if (data.byteLength) out.set(data, 1);
  return out;
}

export function decodeDataPayload(payload: Uint8Array): { data: Uint8Array; end: boolean } {
  if (payload.byteLength < 1) throw new Error("Truncated mux data payload.");
  const flags = payload[0]!;
  if ((flags & ~0x01) !== 0) throw new Error("Unknown mux data flags.");
  return { data: payload.subarray(1), end: (flags & 0x01) !== 0 };
}

export function encodeWindowUpdate(credit: number): Uint8Array {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setUint32(0, credit >>> 0, false);
  return out;
}

export function decodeWindowUpdate(payload: Uint8Array): number {
  if (payload.byteLength !== 4) throw new Error("Invalid window update length.");
  const credit = new DataView(payload.buffer, payload.byteOffset, 4).getUint32(0, false);
  if (credit <= 0) throw new Error("Window update credit must be positive.");
  return credit;
}

export function encodeWsMsgPayload(kind: number, data: Uint8Array, fin = true): Uint8Array {
  const out = new Uint8Array(1 + data.byteLength);
  out[0] = kind | (fin ? WS_MSG_FIN : 0);
  if (data.byteLength) out.set(data, 1);
  return out;
}

export function decodeWsMsgPayload(payload: Uint8Array): { kind: number; fin: boolean; data: Uint8Array } {
  if (payload.byteLength < 1) throw new Error("Truncated WebSocket message payload.");
  const header = payload[0]!;
  const fin = (header & WS_MSG_FIN) !== 0;
  const kind = header & ~WS_MSG_FIN;
  if (kind !== WS_MSG_TEXT && kind !== WS_MSG_BINARY) {
    throw new Error("Invalid WebSocket message kind.");
  }
  return { kind, fin, data: payload.subarray(1) };
}

export function encodeWsClosePayload(code: number, reason = ""): Uint8Array {
  const safeCode = Number.isInteger(code) && code >= 1000 && code <= 4999 ? code : 1000;
  const reasonBytes = textEncoder.encode(reason).subarray(0, 123);
  const out = new Uint8Array(2 + reasonBytes.byteLength);
  new DataView(out.buffer).setUint16(0, safeCode, false);
  if (reasonBytes.byteLength) out.set(reasonBytes, 2);
  return out;
}

export function decodeWsClosePayload(payload: Uint8Array): { code: number; reason: string } {
  if (payload.byteLength < 2) return { code: 1000, reason: "" };
  const code = new DataView(payload.buffer, payload.byteOffset, 2).getUint16(0, false);
  const reason = textDecoder.decode(payload.subarray(2));
  return { code, reason };
}

export async function sealMuxPacket(
  key: Uint8Array,
  seq: number,
  frames: MuxFrame[],
): Promise<Uint8Array> {
  const rawBatch = encodeSubframes(frames);
  if (rawBatch.byteLength > MUX_MAX_DECOMPRESSED_BYTES) {
    throw new Error("Mux batch exceeds maximum plaintext size.");
  }
  let flags = 0;
  let body = rawBatch;
  if (rawBatch.byteLength >= MUX_COMPRESSION_THRESHOLD && supportsPhoneFrameCompression()) {
    try {
      const compressed = await gzipBytes(rawBatch);
      if (compressed.byteLength < rawBatch.byteLength) {
        flags |= MUX_FLAG_GZIP;
        body = compressed;
      }
    } catch {
      // Fall back to uncompressed batch if CompressionStream fails at runtime.
    }
  }
  const plaintext = new Uint8Array(9 + body.byteLength);
  const view = new DataView(plaintext.buffer);
  view.setBigUint64(0, BigInt(seq), false);
  plaintext[8] = flags;
  plaintext.set(body, 9);
  const nonce = sodium.randombytes_buf(24);
  const ciphertext = sodium.crypto_secretbox_easy(plaintext, nonce, key);
  return concat(MUX_MAGIC, nonce, ciphertext);
}

export async function openMuxPacket(
  key: Uint8Array,
  raw: Uint8Array,
): Promise<{ seq: number; frames: MuxFrame[] }> {
  const minBytes = 4 + 24 + 16 + 9;
  if (raw.byteLength < minBytes || !isKmxPacket(raw)) {
    throw new Error("Invalid KMX1 packet header.");
  }
  const nonce = raw.subarray(4, 28);
  const ciphertext = raw.subarray(28);
  const plaintext = sodium.crypto_secretbox_open_easy(ciphertext, nonce, key);
  if (plaintext.byteLength < 9) throw new Error("Truncated KMX1 plaintext.");
  const view = new DataView(plaintext.buffer, plaintext.byteOffset, 9);
  const bigSeq = view.getBigUint64(0, false);
  if (bigSeq > BigInt(Number.MAX_SAFE_INTEGER)) {
    throw new Error("KMX1 sequence number out of safe range.");
  }
  const seq = Number(bigSeq);
  const flags = plaintext[8]!;
  if ((flags & ~MUX_FLAG_GZIP) !== 0) throw new Error("Unsupported KMX1 flags.");
  let body = plaintext.subarray(9);
  if ((flags & MUX_FLAG_GZIP) !== 0) {
    if (!supportsPhoneFrameCompression()) {
      throw new Error("DecompressionStream unavailable for compressed KMX1 batch.");
    }
    body = await gunzipBounded(body, MUX_MAX_DECOMPRESSED_BYTES);
  } else if (body.byteLength > MUX_MAX_DECOMPRESSED_BYTES) {
    throw new Error("KMX1 batch exceeds size limit.");
  }
  return { seq, frames: decodeSubframes(body) };
}

export type PaceLike = {
  next(now: number): number;
};

/** Priority-ordered, frame-coalescing, paced KMX1 sender for the phone client. */
export class MuxOutboundPump {
  private readonly queues: [MuxFrame[], MuxFrame[], MuxFrame[]] = [[], [], []];
  private readonly maxBatch: number;
  private readonly key: Uint8Array;
  private readonly pace: PaceLike;
  private readonly isOpen: () => boolean;
  private readonly sendCiphertext: (ciphertextBase64: string) => void;
  private readonly onError: (error: unknown) => void;
  private seq = 0;
  private scheduled = false;
  private pumping = false;
  private closed = false;
  private queuedBytes = 0;
  private cancelWait: (() => void) | null = null;

  constructor(options: {
    key: Uint8Array;
    maxBatch: number;
    pace: PaceLike;
    isOpen: () => boolean;
    sendCiphertext: (ciphertextBase64: string) => void;
    onError: (error: unknown) => void;
  }) {
    this.key = options.key;
    this.maxBatch = Math.max(4096, Math.min(options.maxBatch, MUX_MAX_BATCH_BYTES));
    this.pace = options.pace;
    this.isOpen = options.isOpen;
    this.sendCiphertext = options.sendCiphertext;
    this.onError = options.onError;
  }

  enqueue(frame: MuxFrame, priority: number = PRIORITY_NORMAL): void {
    if (this.closed) return;
    const size = 9 + frame.payload.byteLength;
    if (size > this.maxBatch) {
      throw new Error(`Mux subframe (${size} B) exceeds batch limit (${this.maxBatch} B).`);
    }
    if (this.queuedBytes + size > MUX_MAX_QUEUED_BYTES) {
      throw new Error("The phone outbound queue is full.");
    }
    const lane = Math.max(PRIORITY_HIGH, Math.min(PRIORITY_BULK, priority));
    this.queues[lane]!.push(frame);
    this.queuedBytes += size;
    this.schedule();
  }

  discardStream(streamId: number): void {
    for (const queue of this.queues) {
      let keep = 0;
      for (const frame of queue) {
        if (frame.streamId === streamId) this.queuedBytes -= 9 + frame.payload.byteLength;
        else queue[keep++] = frame;
      }
      queue.length = keep;
    }
  }

  private hasQueued(): boolean {
    return this.queues[0].length > 0 || this.queues[1].length > 0 || this.queues[2].length > 0;
  }

  private popBatch(): MuxFrame[] {
    const batch: MuxFrame[] = [];
    let used = 0;
    for (const queue of this.queues) {
      while (queue.length > 0) {
        const size = 9 + queue[0]!.payload.byteLength;
        if (batch.length > 0 && used + size > this.maxBatch) return batch;
        batch.push(queue.shift()!);
        used += size;
        this.queuedBytes -= size;
      }
    }
    return batch;
  }

  private schedule(): void {
    if (this.closed || this.scheduled || this.pumping) return;
    this.scheduled = true;
    queueMicrotask(() => {
      this.scheduled = false;
      void this.drain();
    });
  }

  private async drain(): Promise<void> {
    if (this.closed || this.pumping) return;
    this.pumping = true;
    try {
      while (!this.closed && this.hasQueued()) {
        if (!this.isOpen()) {
          throw new Error("PhoneLink mux socket is not open.");
        }
        const delay = this.pace.next(performance.now());
        if (delay > 0) {
          await new Promise<void>((resolve) => {
            const timer = setTimeout(() => {
              this.cancelWait = null;
              resolve();
            }, delay);
            this.cancelWait = () => {
              clearTimeout(timer);
              resolve();
            };
          });
        }
        if (this.closed || !this.hasQueued()) break;
        if (!this.isOpen()) {
          throw new Error("PhoneLink mux socket closed before send.");
        }
        const batch = this.popBatch();
        if (batch.length === 0) break;
        const seq = this.seq++;
        const sealed = await sealMuxPacket(this.key, seq, batch);
        if (this.closed || !this.isOpen()) {
          throw new Error("PhoneLink mux socket closed during seal.");
        }
        const b64 = sodium.to_base64(sealed, sodium.base64_variants.ORIGINAL);
        this.sendCiphertext(b64);
      }
    } catch (error) {
      if (!this.closed) {
        this.close();
        this.onError(error);
      }
    } finally {
      this.pumping = false;
      if (!this.closed && this.hasQueued()) this.schedule();
    }
  }

  close(): void {
    this.closed = true;
    this.cancelWait?.();
    this.cancelWait = null;
    this.queues[0].length = 0;
    this.queues[1].length = 0;
    this.queues[2].length = 0;
    this.queuedBytes = 0;
  }
}
