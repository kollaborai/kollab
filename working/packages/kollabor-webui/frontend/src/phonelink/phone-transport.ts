import sodium from "libsodium-wrappers";
import {
  APP_API_VERSION,
  MIN_HOST_API,
  evaluateVersionGate,
  hostHas as hasHostFeature,
  type VersionGateResult,
} from "./version-gate.ts";

import {
  decodePhoneFrame,
  encodePhoneFrame,
  PHONE_FRAME_CHUNK_BYTES,

  PHONE_RELAY_MAX_FRAME_BYTES,

  PHONE_RELAY_MAX_CIPHERTEXT_CHARS,
  supportsPhoneFrameCompression,
} from "./phone-frame.ts";
import {
  FRAME_CALL_REQ,
  FRAME_CALL_RES,
  FRAME_DIAG,
  FRAME_HTTP_REQ,
  FRAME_HTTP_REQ_BODY,
  FRAME_HTTP_RES_DATA,
  FRAME_HTTP_RES_HEAD,
  FRAME_PING,
  FRAME_PONG,
  FRAME_STREAM_RESET,
  FRAME_WINDOW_UPDATE,
  FRAME_WS_CLOSE,
  FRAME_WS_MSG,
  FRAME_WS_OPEN,
  FRAME_WS_OPENED,
  MLKEM768_CT_BYTES,
  MUX_MAX_BATCH_BYTES,
  MUX_MAX_CHUNK_BYTES,
  MUX_WINDOW_REFILL,
  MuxOutboundPump,
  PQ_KEM,
  PRIORITY_HIGH,
  PRIORITY_NORMAL,
  SlidingReplayWindow,
  WS_MAX_MESSAGE_BYTES,
  WS_MSG_BINARY,
  WS_MSG_TEXT,
  decodeDataPayload,
  decodeHeadPayload,
  decodeWsClosePayload,
  decodeWsMsgPayload,
  encodeDataPayload,
  encodeHeadPayload,
  encodeWindowUpdate,
  encodeWsClosePayload,
  encodeWsMsgPayload,
  isKmxPacket,
  mlkem768Decapsulate,
  mlkem768Keygen,
  openMuxPacket,
  sessionKeysPQ,
} from "./phone-mux.ts";


const PROTOCOL = "kollab-relay/1";
const PHONE_PROTOCOL = "kollab-phonelink/1";
const KEY = /^[0-9a-f]{64}$/;
const ID = /^[0-9a-f]{32}$/;
const STORAGE = "kollab.phonelink.identity.v1";
const PENDING = "kollab.phonelink.pending.v1";
const LEGACY_CHUNK = 8192;
const MAX_BODY = 8 * 1024 * 1024;
const MAX_PHONE_DIAGNOSTICS = 32;
const PHONE_DIAGNOSTIC_EVENTS = new Set([
  "pagehide",
  "freeze",
  "visibility_hidden",
  "visibility_visible",
  "online",
  "wake_probe",
  "offline",
  "load_failure",
  "render_failure",
  "runtime_error",
  "unhandled_rejection",
  "relay_socket_opened",
  "relay_socket_closed",
  "relay_reconnecting",
  "relay_host_session_changed",
  "relay_error",
]);

/** Current browser locale advertised during the authenticated phone hello. */
export function phoneLocaleHello(): { timezone?: string; language?: string } {
  const locale: { timezone?: string; language?: string } = {};
  try {
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (typeof timezone === "string" && timezone.length <= 128) locale.timezone = timezone;
  } catch {
    // Locale metadata is optional; unavailable browser APIs must not block pairing.
  }
  try {
    const language = navigator.language;
    if (typeof language === "string" && language.length <= 64) locale.language = language;
  } catch {
    // Locale metadata is optional; unavailable browser APIs must not block pairing.
  }
  return locale;
}

type PhoneCloseReason =
  | "normal"
  | "going_away"
  | "protocol_error"
  | "unsupported_data"
  | "invalid_payload"
  | "policy_violation"
  | "message_too_big"
  | "mandatory_extension"
  | "internal_error"
  | "service_restart"
  | "try_again_later"
  | "bad_gateway"
  | "tls_handshake"
  | "application"
  | "unknown";
const PHONE_CLOSE_REASONS = new Set<PhoneCloseReason>([
  "normal",
  "going_away",
  "protocol_error",
  "unsupported_data",
  "invalid_payload",
  "policy_violation",
  "message_too_big",
  "mandatory_extension",
  "internal_error",
  "service_restart",
  "try_again_later",
  "bad_gateway",
  "tls_handshake",
  "application",
  "unknown",
]);
function closeReasonForCode(code: number): PhoneCloseReason {
  const known: Record<number, PhoneCloseReason> = {
    1000: "normal",
    1001: "going_away",
    1002: "protocol_error",
    1003: "unsupported_data",
    1007: "invalid_payload",
    1008: "policy_violation",
    1009: "message_too_big",
    1010: "mandatory_extension",
    1011: "internal_error",
    1012: "service_restart",
    1013: "try_again_later",
    1014: "bad_gateway",
    1015: "tls_handshake",
  };
  return known[code] ?? (code >= 3000 && code <= 4999 ? "application" : "unknown");
}
type PhoneDiagnostic = {
  event: string;
  close_code?: number;
  close_reason?: PhoneCloseReason;
  retry_count?: number;
};
type Json = Record<string, any>;
export type PhoneIdentity = {
  id: string;
  room: string;
  host: string;
  expires: number;
  /** Permanent operator-created App Store / Play review invitation. */
  review?: boolean;
  /** The phone's Ed25519 public key; its private keys are sealed in IndexedDB. */
  key?: string;
  /** Only where the browser cannot keep sealed WebCrypto keys. */
  seed?: string;
  approved: boolean;
  computerName?: string;
  lastSeen?: number;
};
type PhoneKeys = { sign: CryptoKey; box: CryptoKey };
type Pending = {
  method: string;
  resolve: (value: Json) => void;
  reject: (error: Error) => void;
};
const join = (...parts: Uint8Array[]) => {
  const result = new Uint8Array(
    parts.reduce((sum, part) => sum + part.length, 0),
  );
  let offset = 0;
  for (const part of parts) {
    result.set(part, offset);
    offset += part.length;
  }
  return result;
};
const hex = (bytes: Uint8Array) => sodium.to_hex(bytes);
const randomId = () => hex(sodium.randombytes_buf(16));
// The phone terminal's output poll (terminal-http-socket.ts), as the code routes address it.
const TERMINAL_POLL = /(?:\/code)?\/terminal\/links\/[^/?]+\/poll(?:\?|$)/;
const base64 = (bytes: Uint8Array) =>
  sodium.to_base64(bytes, sodium.base64_variants.ORIGINAL);

class PhoneMuxWebSocket extends EventTarget {
  static readonly CONNECTING = WebSocket.CONNECTING;
  static readonly OPEN = WebSocket.OPEN;
  static readonly CLOSING = WebSocket.CLOSING;
  static readonly CLOSED = WebSocket.CLOSED;
  readonly CONNECTING = WebSocket.CONNECTING;
  readonly OPEN = WebSocket.OPEN;
  readonly CLOSING = WebSocket.CLOSING;
  readonly CLOSED = WebSocket.CLOSED;
  readyState: number = WebSocket.CONNECTING;
  bufferedAmount = 0;
  extensions = "";
  protocol = "";
  binaryType: BinaryType = "blob";
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  private readonly id = randomId();
  private closed = false;
  private receiveController: AbortController | null = null;
  private remoteCloseSent = false;
  private opening: Promise<void>;
  private sending: Promise<void> = Promise.resolve();
  private readonly transport: PhoneTransport;

  constructor(transport: PhoneTransport, url: string) {
    super();
    this.transport = transport;
    const parsed = new URL(url, location.href);
    const path = parsed.pathname.replace(/^\/engine(?=\/)/, "") + parsed.search;
    this.opening = transport.phoneMuxPacket({ op: "WS_OPEN", id: this.id, path }).then(() => {
      if (this.closed) return;
      this.readyState = WebSocket.OPEN;
      const event = new Event("open");
      this.onopen?.(event);
      this.dispatchEvent(event);
    }).catch(() => {
      if (!this.closed) this.fail();
    });
  }

  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void {
    if (this.readyState !== WebSocket.OPEN) throw new DOMException("WebSocket is not open", "InvalidStateError");
    const raw = typeof data === "string" ? data : data instanceof Blob
      ? ""
      : data instanceof ArrayBuffer || ArrayBuffer.isView(data)
        ? ""
        : String(data);
    try {
      if ((JSON.parse(raw) as { type?: unknown }).type === "auth") return;
    } catch { /* The engine validates non-JSON input. */ }
    this.sending = this.sending.then(async () => {
      await this.transport.phoneMuxPacket({ op: "WS_MSG", id: this.id, data: raw });
      if (!this.closed) void this.receive();
    }).catch(() => {
      if (!this.closed) this.fail();
    });
  }

  close(code = 1000, _reason = ""): void {
    if (this.readyState >= WebSocket.CLOSING) return;
    this.readyState = WebSocket.CLOSING;
    this.receiveController?.abort();
    void this.opening.then(() => this.sending).catch(() => undefined)
      .then(() => this.closeRemote()).finally(() => this.finish(code));
  }

  private async receive(): Promise<void> {
    if (this.receiveController) return;
    const controller = new AbortController();
    this.receiveController = controller;
    while (!this.closed && this.readyState === WebSocket.OPEN) {
      try {
        const result = await this.transport.phoneMuxPacket({ op: "WS_MSG", id: this.id }, controller.signal, "stream", 270000);
        if (result.event === "waiting") continue;
        if (result.event === "close") {
          void this.closeRemote();
          this.finish(Number.isSafeInteger(result.code) ? result.code : 1000);
          return;
        }
        if (result.event === "message") {
          const event = new MessageEvent("message", { data: result.data });
          this.onmessage?.(event);
          this.dispatchEvent(event);
        }
      } catch {
        if (!this.closed) this.fail();
        return;
      }
    }
    if (this.receiveController === controller) this.receiveController = null;
  }

  private fail(): void {
    if (this.closed) return;
    void this.closeRemote();
    this.onerror?.(new Event("error"));
    this.dispatchEvent(new Event("error"));
    this.finish(1006);
  }

  private finish(code: number): void {
    if (this.closed) return;
    void this.closeRemote();
    this.closed = true;
    this.receiveController?.abort();
    this.readyState = WebSocket.CLOSED;
    const event = new CloseEvent("close", { code });
    this.onclose?.(event);
    this.dispatchEvent(event);
  }

  private closeRemote(): Promise<Json> {
    if (this.remoteCloseSent) return Promise.resolve({ closed: true });
    this.remoteCloseSent = true;
    return this.transport.phoneMuxPacket({ op: "WS_CLOSE", id: this.id }).catch(() => ({ closed: false }));
  }
}
const unbase64 = (value: string) =>
  sodium.from_base64(value, sodium.base64_variants.ORIGINAL);
const sha256 = async (bytes: Uint8Array) =>
  new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(bytes)));
const lost = () =>
  new Error(
    "Connection to your computer was lost. An action already sent may still finish there.",
  );

/**
 * How long a connected phone keeps its relay socket open while its host is
 * absent from the roster. The engine legitimately restarts and re-registers,
 * so a briefly missing roster entry must not terminate the link.
 */
// Separate quotas keep chat/event requests available during a three-packet
// media window, with a fourth call slot reserved for close/control operations.
type RequestLane = "normal" | "call" | "stream" | "wake";

export type CallPacket = {
  op: "call_open" | "call_tick" | "call_close";
  id: string;
} & Record<string, Json>;
export type CallResult = Record<string, Json>;

// The relay admits 20 messages at once from a connection and 10 a second after that,
// and closes a connection that goes over (TOKEN_BUCKET_* in relay_service.py). The
// phone keeps well inside that with the same rule: 12 at once, 8 a second. Messages
// after a quiet spell go out at once; a long run is spaced 125 ms apart (#2029).
const SEND_BURST = 12;
const SEND_PER_SECOND = 8;
export class SendPace {
  private tokens = SEND_BURST;
  private last = 0;

  /** Takes the next message's turn; returns how many ms it has to wait first. */
  next(now: number): number {
    this.tokens = Math.min(SEND_BURST, this.tokens + ((now - this.last) / 1000) * SEND_PER_SECOND);
    this.last = now;
    this.tokens -= 1;
    return this.tokens >= 0 ? 0 : Math.ceil((-this.tokens / SEND_PER_SECOND) * 1000);
  }
}

// Hands out seq numbers in call order. Each job waits for the previous one, so
// seq stays in step with the order packets reach the wire.
export class WireSequence {
  private next = 0;
  private chain: Promise<unknown> = Promise.resolve();

  run<T>(make: (seq: number) => Promise<T>): Promise<T> {
    const job = this.chain.then(() => make(this.next++));
    this.chain = job.catch(() => undefined);
    return job;
  }
}

// Decompression and concurrent requests can complete out of order. Keep an
// O(1) bounded replay window rather than scanning every entry per frame (#2056).
export class ReplySequenceWindow {
  private window = new SlidingReplayWindow(512);

  accept(sequence: unknown): boolean {
    return this.window.accept(sequence);
  }
}

// Six user requests at most by default: two normal and four call operations.
// A reserved wake slot stays available for a liveness probe. A computer that
// names lanes (#2021) widens normal and adds stream reads, so an idle event
// stream never holds up another request.
// Waiters stay FIFO within each lane.
export class RequestSlots {
  private active: Record<RequestLane, number> = { normal: 0, call: 0, stream: 0, wake: 0 };
  private limits: Record<RequestLane, number> = { normal: 2, call: 4, stream: 0, wake: 1 };
  private waiters: Array<{
    lane: RequestLane;
    wake: () => void;
    cleanup: () => void;
  }> = [];

  private admit(waiter: (typeof this.waiters)[number]) {
    waiter.cleanup();
    this.active[waiter.lane] += 1;
    waiter.wake();
  }

  /** Takes the lanes from a computer's session reply; anything else keeps the two shared slots. */
  configure(lanes: unknown) {
    const { normal, stream } = (lanes ?? {}) as { normal?: unknown; stream?: unknown };
    const named =
      Number.isSafeInteger(normal) && Number.isSafeInteger(stream) &&
      (normal as number) >= 2 && (normal as number) <= 8 &&
      (stream as number) >= 1 && (stream as number) <= 16;
    this.limits = {
      normal: named ? (normal as number) : 2,
      call: 4,
      stream: named ? (stream as number) : 0,
      wake: 1,
    };
    // Wider lanes admit requests that were already waiting.
    this.waiters = this.waiters.filter((waiter) => {
      if (this.active[waiter.lane] >= this.limits[waiter.lane]) return true;
      this.admit(waiter);
      return false;
    });
  }

  limitFor(lane: RequestLane) {
    return this.limits[lane];
  }

  get inUse() {
    return this.active.normal + this.active.call;
  }

  async acquire(lane: RequestLane, signal?: AbortSignal) {
    if (signal?.aborted) {
      throw signal.reason ?? new DOMException("Aborted", "AbortError");
    }
    if (
      this.active[lane] < this.limitFor(lane) &&
      !this.waiters.some((waiter) => waiter.lane === lane)
    ) {
      this.active[lane] += 1;
      return;
    }
    await new Promise<void>((wake, reject) => {
      const onAbort = () => {
        const index = this.waiters.indexOf(entry);
        if (index >= 0) this.waiters.splice(index, 1);
        entry.cleanup();
        reject(signal?.reason ?? new DOMException("Aborted", "AbortError"));
      };
      const entry = {
        lane,
        wake,
        cleanup: () => signal?.removeEventListener("abort", onAbort),
      };
      this.waiters.push(entry);
      signal?.addEventListener("abort", onAbort, { once: true });
    });
  }

  release(lane: RequestLane) {
    this.active[lane] -= 1;
    const index = this.waiters.findIndex(
      (waiter) => waiter.lane === lane,
    );
    if (index < 0) return;
    const [waiter] = this.waiters.splice(index, 1);
    this.admit(waiter);
  }
}

// Packet slots alone do not bound open HTTP exchanges: a startup burst can
// send every start before its uploads and reads. Leave four of the computer's
// sixteen exchanges free while holding each lease until end or cancel ACK.
class HttpExchanges {
  private active = new Set<() => void>();
  private waiting: Array<{
    resolve: (release: () => void) => void;
    reject: (reason: unknown) => void;
    cleanup: () => void;
  }> = [];

  acquire(signal?: AbortSignal): Promise<() => void> {
    if (signal?.aborted) return Promise.reject(signal.reason);
    if (this.active.size < 12) return Promise.resolve(this.lease());
    return new Promise((resolve, reject) => {
      const abort = () => {
        this.waiting = this.waiting.filter((entry) => entry !== waiter);
        waiter.cleanup();
        reject(signal?.reason);
      };
      const waiter = { resolve, reject, cleanup: () => signal?.removeEventListener("abort", abort) };
      this.waiting.push(waiter);
      signal?.addEventListener("abort", abort, { once: true });
    });
  }

  private lease(): () => void {
    const release = () => {
      if (!this.active.delete(release)) return;
      const waiter = this.waiting.shift();
      if (waiter) {
        waiter.cleanup();
        waiter.resolve(this.lease());
      }
    };
    this.active.add(release);
    return release;
  }

  reset() {
    this.active.clear();
    for (const waiter of this.waiting.splice(0)) {
      waiter.cleanup();
      waiter.reject(lost());
    }
  }
}

export const HOST_MISSING_GRACE_MS = 15_000;

/** What a relay peers frame means for the tracked host session. Pure so the
 * tolerance rules stay unit-testable; the transport applies it. */
export type HostSnapshotDecision =
  | { action: "lost"; why: "invalid" | "missing" }
  | { action: "present"; session: string }
  | { action: "changed"; session: string }
  | { action: "absent"; missingSinceMs: number };

export function hostSnapshotDecision(
  peers: Json,
  hostKey: string,
  knownSession: string,
  missingSinceMs: number,
  nowMs: number,
): HostSnapshotDecision {
  if (!Array.isArray(peers) || peers.length > 256)
    return { action: "lost", why: "invalid" };
  // Fail closed on entries that are not {key, session} string pairs: a
  // hostile roster row must not throw out of the snapshot handler and
  // kill the phone link (mirrors the engine's _set_peers validation).
  if (
    peers.some(
      (p: Json) =>
        typeof p !== "object" ||
        p === null ||
        typeof p.key !== "string" ||
        typeof p.session !== "string",
    )
  )
    return { action: "lost", why: "invalid" };
  const host = peers.find((p: Json) => p.key === hostKey);
  if (host === undefined) {
    // Before the first settle the handshake requires the host to be listed;
    // afterwards a missing host is only fatal once the grace window lapses.
    if (!knownSession) return { action: "lost", why: "missing" };
    // A missingSinceMs of 0 means no clock is running yet: the first absent
    // snapshot starts it at nowMs, so the grace window can actually elapse
    // instead of comparing against the epoch and failing closed at once.
    const since = missingSinceMs || nowMs;
    return nowMs - since >= HOST_MISSING_GRACE_MS
      ? { action: "lost", why: "missing" }
      : { action: "absent", missingSinceMs: since };
  }
  if (typeof host.session !== "string" || !ID.test(host.session))
    return { action: "lost", why: "invalid" };
  // A new relay session retains the approved host identity, but its packet
  // session must be replaced by a fresh handshake before requests resume.
  return knownSession && knownSession !== host.session
    ? { action: "changed", session: host.session }
    : { action: "present", session: host.session };
}

/** 12 characters in groups of four; the computer shows the same code. */
export function pairingCode(key: string) {
  const head = key.slice(0, 12).toUpperCase();
  return [head.slice(0, 4), head.slice(4, 8), head.slice(8, 12)].join("-");
}

/** Derived from the host key in the QR; the computer shows the same fingerprint. */
export async function hostFingerprint(hostKey: string) {
  await sodium.ready;
  const digest = hex(
    await sha256(join(sodium.from_string("kollab-phonelink-fingerprint/1\n"), sodium.from_hex(hostKey))),
  )
    .slice(0, 20)
    .toUpperCase();
  return digest.match(/.{4}/g)!.join("-");
}

function storedIdentity(raw: string): PhoneIdentity | null {
  try {
    const value = JSON.parse(raw);
    if (
      value && ID.test(value.id) && KEY.test(value.room) &&
      KEY.test(value.host) && (KEY.test(value.key) || KEY.test(value.seed)) &&
      Number.isSafeInteger(value.expires) && typeof value.approved === "boolean"
    ) return value;
  } catch { /* Invalid storage cannot replace an approved saved link. */ }
  return null;
}

// PKCS #8 headers (RFC 8410) for a 32-byte Ed25519 seed and a 32-byte X25519 key.
const ED25519_PKCS8 = "302e020100300506032b657004220420";
const X25519_PKCS8 = "302e020100300506032b656e04220420";
const KEYS = "kollab-phonelink-keys";

function keyDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open(KEYS, 1);
    open.onupgradeneeded = () => open.result.createObjectStore("keys");
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}
async function keyStore<T>(
  mode: IDBTransactionMode,
  run: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const db = await keyDatabase();
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction("keys", mode);
      const request = run(transaction.objectStore("keys"));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = transaction.onabort = () =>
        reject(transaction.error ?? request.error);
    });
  } finally {
    db.close();
  }
}

/** A seed's Ed25519 key and its X25519 twin as non-extractable WebCrypto keys:
 * the same keys on the wire, which script on this page can use but never copy out. */
export async function importSeed(
  seed: Uint8Array,
): Promise<PhoneKeys & { key: string }> {
  const pair = sodium.crypto_sign_seed_keypair(seed);
  const curve = sodium.crypto_sign_ed25519_sk_to_curve25519(pair.privateKey);
  const signDer = join(sodium.from_hex(ED25519_PKCS8), seed);
  const boxDer = join(sodium.from_hex(X25519_PKCS8), curve);
  try {
    return {
      key: hex(pair.publicKey),
      sign: await crypto.subtle.importKey("pkcs8", signDer, { name: "Ed25519" }, false, ["sign"]),
      box: await crypto.subtle.importKey("pkcs8", boxDer, { name: "X25519" }, false, ["deriveBits"]),
    };
  } finally {
    for (const secret of [pair.privateKey, curve, signDer, boxDer]) sodium.memzero(secret);
  }
}

/** HSalsa20 of a 32-byte key and a zero input: crypto_box_beforenm's last step. */
function hsalsa20(key: Uint8Array): Uint8Array {
  const view = new DataView(key.buffer, key.byteOffset, 32);
  const x = new Uint32Array(16); // x[6..9] stay 0: the zero input
  [x[0], x[5], x[10], x[15]] = [0x61707865, 0x3320646e, 0x79622d32, 0x6b206574]; // "expand 32-byte k"
  for (let i = 0; i < 4; i++) {
    x[1 + i] = view.getUint32(i * 4, true);
    x[11 + i] = view.getUint32(16 + i * 4, true);
  }
  const rotl = (value: number, shift: number) => (value << shift) | (value >>> (32 - shift));
  const quarter = (a: number, b: number, c: number, d: number) => {
    x[b] ^= rotl(x[a] + x[d], 7);
    x[c] ^= rotl(x[b] + x[a], 9);
    x[d] ^= rotl(x[c] + x[b], 13);
    x[a] ^= rotl(x[d] + x[c], 18);
  };
  for (let round = 0; round < 20; round += 2) {
    quarter(0, 4, 8, 12); quarter(5, 9, 13, 1); quarter(10, 14, 2, 6); quarter(15, 3, 7, 11);
    quarter(0, 1, 2, 3); quarter(5, 6, 7, 4); quarter(10, 11, 8, 9); quarter(15, 12, 13, 14);
  }
  const out = new Uint8Array(32);
  const write = new DataView(out.buffer);
  [0, 5, 10, 15, 6, 7, 8, 9].forEach((word, i) => write.setUint32(i * 4, x[word], true));
  x.fill(0);
  return out;
}

/** crypto_box_beforenm with the phone's WebCrypto X25519 key (the standard
 * libsodium-wrappers build does not export crypto_core_hsalsa20). */
export async function hostBoxKey(box: CryptoKey, hostCurve: Uint8Array): Promise<Uint8Array> {
  const host = await crypto.subtle.importKey("raw", new Uint8Array(hostCurve), { name: "X25519" }, false, []);
  const shared = new Uint8Array(
    await crypto.subtle.deriveBits({ name: "X25519", public: host }, box, 256),
  );
  try {
    return hsalsa20(shared);
  } finally {
    sodium.memzero(shared);
  }
}

/** A seed becomes sealed keys in IndexedDB. A browser that cannot keep them
 * (no WebCrypto Ed25519 and X25519, or no IndexedDB) keeps the seed, as before. */
async function sealed(identity: PhoneIdentity): Promise<PhoneIdentity> {
  if (!identity.seed) return identity;
  const seed = sodium.from_hex(identity.seed);
  try {
    const { key, sign, box } = await importSeed(seed);
    await keyStore("readwrite", (store) => store.put({ sign, box }, identity.id));
    // WebKit can commit an X25519 CryptoKey but return no record when reading
    // it (WebKit #312279). Keep the seed until both keys survive a round trip.
    const saved = await keyStore<PhoneKeys | undefined>("readonly", (store) =>
      store.get(identity.id),
    );
    if (!saved?.sign || !saved.box) return identity;
    return {
      id: identity.id,
      room: identity.room,
      host: identity.host,
      expires: identity.expires,
      key,
      approved: identity.approved,
    };
  } catch {
    return identity;
  } finally {
    sodium.memzero(seed);
  }
}

/** Drops the sealed keys of links this phone replaced. */
function pruneKeys(keep: string): Promise<unknown> {
  return keyStore("readwrite", (store) => {
    const request = store.openCursor();
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      if (cursor.key !== keep) cursor.delete();
      cursor.continue();
    };
    return request;
  }).catch(() => undefined);
}

export async function phoneIdentity(): Promise<PhoneIdentity> {
  await sodium.ready;
  const parameters = new URLSearchParams(window.location.hash.slice(1));
  if (parameters.has("room")) {
    // Fragments never reach the server. Remove it before mounting any app UI.
    history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search,
    );
    const identity = {
      id: parameters.get("id") ?? "",
      room: parameters.get("room") ?? "",
      host: parameters.get("host") ?? "",
      expires: Number(parameters.get("expires")),
      review: parameters.get("review") === "1",
      seed: hex(sodium.randombytes_buf(32)),
      approved: false,
    };
    if (
      parameters.get("v") !== "1" ||
      !ID.test(identity.id) ||
      !KEY.test(identity.room) ||
      !KEY.test(identity.host) ||
      !Number.isSafeInteger(identity.expires) ||
      identity.expires <= Date.now() / 1000 ||
      (!identity.review && identity.expires > Date.now() / 1000 + 330) ||
      (parameters.has("review") && !identity.review)
    ) {
      throw new Error(
        "This QR code has expired or is invalid. Create a new one on your computer.",
      );
    }
    const scanned = await sealed(identity);
    try {
      sessionStorage.setItem(PENDING, JSON.stringify(scanned));
    } catch {
      /* This window still owns the invitation. */
    }
    return scanned;
  }
  let readable = false;
  let pending: string | null = null;
  try {
    pending = sessionStorage.getItem(PENDING);
    readable = true;
  } catch { /* The permanent store may still be available. */ }
  if (pending) {
    const identity = storedIdentity(pending);
    if (identity && !identity.approved && identity.expires > Date.now() / 1000)
      return identity;
    try { sessionStorage.removeItem(PENDING); } catch { /* Storage may be blocked. */ }
  }
  let saved: string | null = null;
  try {
    saved = localStorage.getItem(STORAGE);
    readable = true;
  } catch { /* Keep the storage error actionable below. */ }
  if (!readable)
    throw new Error(
      "This browser cannot read its saved link. Scan a new QR code from your computer.",
    );
  if (!saved)
    throw new Error(
      pending
        ? "This QR code has expired or is invalid. Create a new one on your computer."
        : "Open Settings → PhoneLink on your computer and scan its QR code to link this phone.",
    );
  const identity = storedIdentity(saved);
  if (!identity || !identity.approved)
    throw new Error(
      "This browser's saved link is invalid. Scan a new QR code.",
    );
  // A link an older loader saved with its seed moves into sealed keys here.
  const ready = await sealed(identity);
  if (ready !== identity)
    try {
      localStorage.setItem(STORAGE, JSON.stringify(ready));
    } catch { /* The seed stays until a later launch can save the sealed link. */ }
  return ready;
}

const textEncoder = new TextEncoder();
const textDecoder = new TextDecoder();

type MuxHttpEntry = {
  streamId: number;
  headResolved: boolean;
  resolveHead: (response: Response) => void;
  rejectHead: (error: Error) => void;
  chunks: Uint8Array[];
  ended: boolean;
  error: Error | null;
  controller: ReadableStreamDefaultController<Uint8Array> | null;
  consumedSinceUpdate: number;
  aborted: boolean;
  cleanupAbort: () => void;
  pump: () => void;
};

type MuxCallEntry = {
  resolve: (value: CallResult) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
  cleanupAbort: () => void;
};

type MuxWsEntry = {
  streamId: number;
  socket: MuxWebSocket;
  openTimer: ReturnType<typeof setTimeout>;
  fragKind: number | null;
  fragChunks: Uint8Array[];
  fragBytes: number;
};

function makeCloseEvent(code: number, reason: string): CloseEvent {
  if (typeof CloseEvent !== "undefined") {
    return new CloseEvent("close", { code, reason, wasClean: code === 1000 });
  }
  const event = new Event("close") as CloseEvent & { code: number; reason: string; wasClean: boolean };
  Object.defineProperties(event, {
    code: { value: code },
    reason: { value: reason },
    wasClean: { value: code === 1000 },
  });
  return event;
}

/** Same-origin WebSocket shim tunneled over PhoneLink's KMX1 mux channel (#2053). */
export class MuxWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readonly CONNECTING = 0;
  readonly OPEN = 1;
  readonly CLOSING = 2;
  readonly CLOSED = 3;

  readonly url: string;
  readonly protocol = "";
  readonly extensions = "";
  binaryType: BinaryType = "blob";
  bufferedAmount = 0;
  readyState = 0;

  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;

  private listeners = new Map<string, Set<EventListener>>();
  private sendFn: ((data: string | Uint8Array) => void) | null = null;
  private closeFn: ((code: number, reason: string) => void) | null = null;

  constructor(url: string, attach: (ws: MuxWebSocket) => void) {
    this.url = url;
    attach(this);
  }

  /** @internal */
  _bind(
    sendFn: (data: string | Uint8Array) => void,
    closeFn: (code: number, reason: string) => void,
  ): void {
    this.sendFn = sendFn;
    this.closeFn = closeFn;
  }

  /** @internal */
  _handleOpen(): void {
    if (this.readyState !== 0) return;
    this.readyState = 1;
    this.dispatch("open", new Event("open"));
  }

  /** @internal */
  _handleMessage(data: string | Uint8Array): void {
    if (this.readyState !== 1) return;
    const payload =
      typeof data === "string"
        ? data
        : this.binaryType === "arraybuffer"
          ? data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength)
          : new Blob([new Uint8Array(data)]);
    this.dispatch("message", new MessageEvent("message", { data: payload }));
  }

  /** @internal */
  _handleError(): void {
    if (this.readyState === 3) return;
    this.dispatch("error", new Event("error"));
  }

  /** @internal */
  _handleClose(code = 1000, reason = ""): void {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.sendFn = null;
    this.closeFn = null;
    this.dispatch("close", makeCloseEvent(code, reason));
  }

  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void {
    if (this.readyState !== 1 || !this.sendFn) {
      throw new DOMException("WebSocket is not open.", "InvalidStateError");
    }
    if (typeof data === "string") {
      this.sendFn(data);
    } else if (ArrayBuffer.isView(data)) {
      this.sendFn(new Uint8Array(data.buffer, data.byteOffset, data.byteLength));
    } else if (data instanceof ArrayBuffer) {
      this.sendFn(new Uint8Array(data));
    } else if (typeof Blob !== "undefined" && data instanceof Blob) {
      void data.arrayBuffer().then((buf) => {
        if (this.readyState === 1 && this.sendFn) this.sendFn(new Uint8Array(buf));
      });
    } else {
      this.sendFn(String(data));
    }
  }

  close(code = 1000, reason = ""): void {
    if (this.readyState >= 2) return;
    this.readyState = 2;
    const closer = this.closeFn;
    this.closeFn = null;
    this.sendFn = null;
    closer?.(code, reason);
    this._handleClose(code, reason);
  }

  addEventListener(type: string, listener: EventListener | EventListenerObject | null): void {
    if (!listener) return;
    const fn: EventListener =
      typeof listener === "function" ? listener : (event) => listener.handleEvent(event);
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(fn);
  }

  removeEventListener(type: string, listener: EventListener | EventListenerObject | null): void {
    if (!listener || typeof listener !== "function") return;
    this.listeners.get(type)?.delete(listener);
  }

  private dispatch(type: string, event: Event): void {
    const handler =
      type === "open"
        ? this.onopen
        : type === "message"
          ? this.onmessage
          : type === "close"
            ? this.onclose
            : type === "error"
              ? this.onerror
              : null;
    if (handler) (handler as (ev: Event) => void)(event);
    const set = this.listeners.get(type);
    if (set) {
      for (const listener of Array.from(set)) listener(event);
    }
  }
}

/** Browser implementation of the existing session-bound NaCl + PQ mux relay transport. */
export class PhoneTransport {
  private socket: WebSocket | null = null;
  private session = "";
  private hostSession = "";
  private hostMissingSince = 0;
  private hostMissingTimer: ReturnType<typeof setTimeout> | null = null;
  private key = "";
  private signer: CryptoKey | Uint8Array | null = null;
  private hostBox: Uint8Array | null = null;
  private roomHash = "";
  private pending = new Map<string, Pending>();
  private seen = new Map<string, number>();
  private seenByExpiry = new Map<number, Set<string>>();
  private opening: Promise<void> | null = null;
  private incoming: Uint8Array | null = null;
  private outgoing: Uint8Array | null = null;

  private frameCompression = false;
  private chunkSize = LEGACY_CHUNK;
  private zeroBodyAutorun = false;
  private oneMessage = false;
  private pqKem: string | null = null;
  private mux = false;
  private muxMaxBatch = MUX_MAX_BATCH_BYTES;
  private muxPump: MuxOutboundPump | null = null;
  private muxRecvChain: Promise<void> = Promise.resolve();
  private nextMuxStreamId = 1;
  private muxHttpStreams = new Map<number, MuxHttpEntry>();
  private muxCallPending = new Map<number, MuxCallEntry>();
  private muxWsStreams = new Map<number, MuxWsEntry>();
  private wakeProbeToken: string | null = null;
  private wakeProbeTimer: ReturnType<typeof setTimeout> | null = null;
  private immediateReconnect = false;
  private wsShimInstalled = false;
  private wire = new WireSequence();
  private received = new ReplySequenceWindow();
  private slots = new RequestSlots();
  private httpExchanges = new HttpExchanges();
  private sending: Promise<void> = Promise.resolve();
  private pace = new SendPace();
  private closed = false;
  private retry: ReturnType<typeof setTimeout> | null = null;
  private waking: Promise<void> | null = null;
  private lastWakeProbeAt = Number.NEGATIVE_INFINITY;
  private reconnectCount = 0;
  private lastSeenSavedAt = 0;
  private diagnosticQueue: PhoneDiagnostic[] = [];
  private flushingDiagnostics: Promise<void> | null = null;
  private onState: (state: string, code?: string, gate?: VersionGateResult) => void;
  private versionGate: VersionGateResult | null = null;
  private hostFeatures: string[] = [];

  /** What the last try failed on (#2173). Null while the link works, and while nobody can tell. */
  trouble: "relay" | "computer" | "pairing" | "expired" | null = null;

  readonly identity: PhoneIdentity;

  constructor(
    identity: PhoneIdentity,
    onState: (state: string, code?: string, gate?: VersionGateResult) => void,
  ) {
    // No parameter property: Node's type-stripping test runner rejects it.
    this.identity = identity;
    this.onState = onState;
  }

  /** The relay this phone uses, by name. */
  get relayHost() {
    return new URL(this.relayOrigin()).hostname;
  }

  get pairingCode() {
    return pairingCode(this.key);
  }

  get negotiatedPqKem(): string | null {
    return this.pqKem;
  }

  get muxEnabled(): boolean {
    return this.mux;
  }

  hostHas(feature: string): boolean {
    return hasHostFeature(this.hostFeatures, feature);
  }

  /** Ask the paired computer to remove the phone identified by this session. */
  async unpair(): Promise<void> {
    const result = await this.request("phone_unpair", {}, undefined, 10_000);
    if (result.revoked !== true) throw lost();
  }

  private noteHostSeen(): void {
    const now = Date.now();
    this.identity.lastSeen = now;
    if (now - this.lastSeenSavedAt < 60_000) return;
    this.lastSeenSavedAt = now;
    try {
      localStorage.setItem(STORAGE, JSON.stringify(this.identity));
    } catch {
      // Keep the current timestamp in memory; a later response can persist it.
    }
  }

  private syncPhoneWsFlag(enabled: boolean): void {
    if (!this.wsShimInstalled || typeof window === "undefined") return;
    // The legacy stream fallback can open the terminal before the PQ mux is ready.
    (window as Window & { __KOLLAB_PHONE_WS__?: boolean }).__KOLLAB_PHONE_WS__ = enabled || this.wsShimInstalled;
  }

  /** Queue fixed event codes and allowlisted transport metadata; never raw errors. */
  reportDiagnostic(
    event: string,
    fields: {
      close_code?: number;
      close_reason?: PhoneCloseReason;
      retry_count?: number;
    } = {},
  ): Promise<void> {
    if (this.closed || !PHONE_DIAGNOSTIC_EVENTS.has(event))
      return Promise.resolve();
    const payload: PhoneDiagnostic = { event };
    if (
      Number.isSafeInteger(fields.close_code) &&
      fields.close_code! >= 1000 &&
      fields.close_code! <= 4999
    )
      payload.close_code = fields.close_code;
    if (
      event === "relay_socket_closed" &&
      payload.close_code !== undefined &&
      typeof fields.close_reason === "string" &&
      PHONE_CLOSE_REASONS.has(fields.close_reason)
    )
      payload.close_reason = fields.close_reason;
    if (
      Number.isSafeInteger(fields.retry_count) &&
      fields.retry_count! >= 0 &&
      fields.retry_count! <= 10_000
    )
      payload.retry_count = fields.retry_count;
    const last = this.diagnosticQueue[this.diagnosticQueue.length - 1];
    if (
      last?.event === payload.event &&
      last.close_code === payload.close_code &&
      last.close_reason === payload.close_reason &&
      last.retry_count === payload.retry_count
    )
      return Promise.resolve();
    if (this.diagnosticQueue.length >= MAX_PHONE_DIAGNOSTICS)
      this.diagnosticQueue.shift();
    this.diagnosticQueue.push(payload);
    return this.flushDiagnostics();
  }

  private flushDiagnostics(): Promise<void> {
    if (this.flushingDiagnostics) return this.flushingDiagnostics;
    if (
      this.closed ||
      !this.outgoing ||
      !this.incoming ||
      this.socket?.readyState !== WebSocket.OPEN ||
      this.diagnosticQueue.length === 0
    )
      return Promise.resolve();
    if (this.mux && this.muxPump) {
      while (this.diagnosticQueue.length > 0) {
        const payload = this.diagnosticQueue.shift()!;
        try {
          this.muxPump.enqueue(
            {
              type: FRAME_DIAG,
              streamId: 0,
              payload: textEncoder.encode(JSON.stringify(payload)),
            },
            PRIORITY_HIGH,
          );
        } catch {
          this.diagnosticQueue.unshift(payload);
          break;
        }
      }
      return Promise.resolve();
    }
    let failed = false;
    const flush = async () => {
      try {
        while (
          !this.closed &&
          this.outgoing &&
          this.incoming &&
          this.socket?.readyState === WebSocket.OPEN &&
          this.diagnosticQueue.length > 0
        ) {
          const payload = this.diagnosticQueue[0]!;
          try {
            await this.request("phone_diagnostic", payload, undefined, 5000);
          } catch {
            failed = true;
            break;
          }
          // A full queue may have dropped the head while it was sent.
          if (this.diagnosticQueue[0] === payload) this.diagnosticQueue.shift();
        }
      } finally {
        this.flushingDiagnostics = null;
        if (
          !failed &&
          this.diagnosticQueue.length > 0 &&
          !this.closed &&
          this.outgoing &&
          this.incoming &&
          this.socket?.readyState === WebSocket.OPEN
        )
          void this.flushDiagnostics();
      }
    };
    this.flushingDiagnostics = flush();
    return this.flushingDiagnostics;
  }

  private armHostMissingTimer(sinceMs: number) {
    const remaining = Math.max(HOST_MISSING_GRACE_MS - (Date.now() - sinceMs), 0);
    this.clearHostMissingTimer();
    this.hostMissingTimer = setTimeout(() => {
      this.hostMissingTimer = null;
      // Still missing after the grace window: run the normal socket-close
      // path so the phone reports offline and reconnects on its own.
      if (this.hostMissingSince) this.closeSocket();
    }, remaining);
  }

  private clearHostMissingTimer() {
    if (this.hostMissingTimer) {
      clearTimeout(this.hostMissingTimer);
      this.hostMissingTimer = null;
    }
  }

  connect(): Promise<void> {
    if (this.closed) return Promise.reject(lost());
    if (this.versionGate) return Promise.resolve();
    if (this.opening) return this.opening;
    if (this.incoming && this.outgoing && this.socket?.readyState === WebSocket.OPEN)
      return Promise.resolve();
    const before = this.socket;
    this.opening = this.open()
      .catch((error) => {
        this.reportDiagnostic("relay_error");
        if (this.socket === before) this.trouble = "pairing"; // it never got to a relay, and no other try follows
        this.closeSocket();
        throw error;
      })
      .finally(() => {
        this.opening = null;
      });
    return this.opening;
  }

  /** Recheck the relay promptly when the page returns to the foreground or network. */
  wake(): Promise<void> {
    if (this.closed || this.versionGate || !this.identity.approved) return Promise.resolve();
    if (this.retry !== null) {
      clearTimeout(this.retry);
      this.retry = null;
      const opening = this.opening;
      return (async () => {
        if (opening) await opening.catch(() => undefined);
        if (!this.closed && this.identity.approved) {
          await this.connect().catch(() => undefined);
        }
      })();
    }
    if (this.waking) return this.waking;
    this.waking = this.wakeNow().finally(() => {
      this.waking = null;
    });
    return this.waking;
  }

  private async wakeNow() {
    if (this.opening) await this.opening.catch(() => undefined);
    if (this.closed || this.versionGate || !this.identity.approved) return;
    const pendingRetry = this.retry;
    if (pendingRetry !== null) {
      clearTimeout(pendingRetry);
      this.retry = null;
    }
    const socket = this.socket;
    if (!socket || socket.readyState === WebSocket.CLOSED || socket.readyState === WebSocket.CLOSING) {
      if (!this.opening) await this.connect().catch(() => undefined);
      return;
    }
    if (socket.readyState !== WebSocket.OPEN) return;
    if (this.mux && this.muxPump) {
      if (this.wakeProbeTimer !== null) return;
      const tokenBytes = sodium.randombytes_buf(8);
      this.wakeProbeToken = hex(tokenBytes);
      this.wakeProbeTimer = setTimeout(() => {
        this.wakeProbeTimer = null;
        this.wakeProbeToken = null;
        if (this.socket === socket && !this.closed) {
          this.immediateReconnect = true;
          this.closeSocket(socket);
        }
      }, 2500);
      this.muxPump.enqueue(
        { type: FRAME_PING, streamId: 0, payload: tokenBytes },
        PRIORITY_HIGH,
      );
      return;
    }
    const now = performance.now();
    if (now - this.lastWakeProbeAt < 1000) return;
    this.lastWakeProbeAt = now;
    const probe = new AbortController();
    const probeTimeout = setTimeout(() => probe.abort(lost()), 2000);
    try {
      await this.request(
        "phone_diagnostic",
        { event: "wake_probe" },
        probe.signal,
        2000,
        "wake",
      );
      return;
    } catch {
      this.closeSocket(socket);
      if (this.socket === socket) this.socket = null;
      if (this.retry) {
        clearTimeout(this.retry);
        this.retry = null;
      }
    } finally {
      clearTimeout(probeTimeout);
    }
    if (!this.closed) await this.connect().catch(() => undefined);
  }

  private clearWakeProbe() {
    if (this.wakeProbeTimer !== null) {
      clearTimeout(this.wakeProbeTimer);
      this.wakeProbeTimer = null;
    }
    this.wakeProbeToken = null;
  }

  private resetPacketSession() {
    this.clearWakeProbe();
    this.httpExchanges.reset();
    this.seen.clear();
    this.seenByExpiry.clear();
    if (this.muxPump) {
      this.muxPump.close();
      this.muxPump = null;
    }
    this.mux = false;
    this.syncPhoneWsFlag(false);
    this.muxRecvChain = Promise.resolve();
    this.pqKem = null;
    this.muxMaxBatch = MUX_MAX_BATCH_BYTES;
    const error = lost();
    for (const entry of this.muxHttpStreams.values()) {
      entry.cleanupAbort();
      if (!entry.headResolved) {
        entry.headResolved = true;
        entry.rejectHead(error);
      } else if (!entry.ended && !entry.error) {
        entry.error = error;
        entry.pump();
      }
    }
    this.muxHttpStreams.clear();
    for (const call of this.muxCallPending.values()) {
      clearTimeout(call.timer);
      call.cleanupAbort();
      call.reject(error);
    }
    this.muxCallPending.clear();
    for (const ws of this.muxWsStreams.values()) {
      clearTimeout(ws.openTimer);
      ws.socket._handleError();
      ws.socket._handleClose(1006, "Connection lost");
    }
    this.muxWsStreams.clear();
    for (const key of [this.incoming, this.outgoing])
      if (key) sodium.memzero(key);
    this.incoming = this.outgoing = null;
    this.frameCompression = false;
    this.chunkSize = LEGACY_CHUNK;
    this.zeroBodyAutorun = false;
    this.oneMessage = false;
    for (const request of this.pending.values()) request.reject(error);
    this.pending.clear();
  }

  private closeSocket(socket = this.socket) {
    if (!socket) return;
    if (this.socket === socket) this.resetPacketSession();
    socket.close();
  }

  /** This link's keys: sealed WebCrypto keys, or the seed where the browser has none. */
  private async loadKeys() {
    const host = new Uint8Array(
      sodium.crypto_sign_ed25519_pk_to_curve25519(sodium.from_hex(this.identity.host)),
    );
    if (this.identity.seed) {
      const pair = sodium.crypto_sign_seed_keypair(sodium.from_hex(this.identity.seed));
      const curve = sodium.crypto_sign_ed25519_sk_to_curve25519(pair.privateKey);
      this.key = hex(pair.publicKey);
      this.signer = pair.privateKey;
      this.hostBox = sodium.crypto_box_beforenm(host, curve);
      sodium.memzero(curve);
      return;
    }
    const keys = await keyStore<PhoneKeys | undefined>("readonly", (store) =>
      store.get(this.identity.id),
    ).catch(() => undefined);
    if (!keys || !this.identity.key)
      throw new Error("This browser's saved link is invalid. Scan a new QR code.");
    this.key = this.identity.key;
    this.signer = keys.sign;
    this.hostBox = await hostBoxKey(keys.box, host);
  }

  private async sign(message: Uint8Array) {
    const signer = this.signer;
    if (!signer) throw lost();
    return signer instanceof Uint8Array
      ? sodium.crypto_sign_detached(message, signer)
      : new Uint8Array(await crypto.subtle.sign("Ed25519", signer, new Uint8Array(message)));
  }

  private relayOrigin() {
    if (location.origin !== "tauri://localhost" && location.origin !== "http://tauri.localhost")
      return location.origin;

    let directory: string | null = null;
    try {
      directory = localStorage.getItem("kollab.phone.directory");
    } catch {
      // Treat unavailable storage like an invalid or missing invite.
    }
    let url: URL | null = null;
    try {
      if (directory) url = new URL(directory);
    } catch {
      // The checks below return one clear message for every invalid directory.
    }
    if (
      !directory || !url || url.protocol !== "https:" ||
      url.pathname !== "/relay/v1/phone/" || url.search !== "" || url.hash !== "" ||
      url.username !== "" || url.password !== "" ||
      directory !== url.origin + "/relay/v1/phone/"
    )
      throw new Error("PhoneLink needs a valid saved relay directory. Scan the invite again.");
    return url.origin;
  }

  /** A paired phone, or one whose pairing link can still be approved. */
  private canReconnect() {
    return this.identity.approved || this.identity.expires > Date.now() / 1000;
  }

  private async open() {
    const relayOrigin = this.relayOrigin();
    await sodium.ready;
    if (!this.hostBox) await this.loadKeys();
    if (this.closed) throw lost();
    this.roomHash = hex(await sha256(sodium.from_hex(this.identity.room)));
    this.session = randomId();
    this.hostSession = "";
    this.clearHostMissingTimer();
    this.hostMissingSince = 0;
    this.onState("connecting", this.pairingCode);
    this.hostFeatures = [];
    const relay = new URL(relayOrigin);
    const scheme = relay.protocol === "https:" ? "wss:" : "ws:";
    if (
      relay.protocol !== "https:" &&
      !["localhost", "127.0.0.1", "[::1]"].includes(relay.hostname)
    )
      throw new Error("PhoneLink needs a secure HTTPS connection.");
    // The native protocol name contains '/', which browsers forbid in a
    // Sec-WebSocket-Protocol token. Validate it in the signed challenge instead.
    const socket = new WebSocket(
      `${scheme}//${relay.host}/relay/v1/phone/ws`,
    );
    this.socket = socket;
    // Whom this try waits for: the relay until it lets the phone in, then the computer until it is there.
    let silent: PhoneTransport["trouble"] = "relay";
    await new Promise<void>((resolve, reject) => {
      let settled = false;
      const timer = setTimeout(() => {
        if (!settled) {
          settled = true;
          reject(lost());
          this.closeSocket(socket);
        }
      }, 15000);
      socket.onmessage = (event) => {
        try {
          if (typeof event.data !== "string" || event.data.length > PHONE_RELAY_MAX_FRAME_BYTES)
            throw lost();
          const frame = JSON.parse(event.data);
          if (frame.type === "challenge") {
            if (
              frame.protocol !== PROTOCOL ||
              frame.origin !== relayOrigin ||
              !KEY.test(frame.nonce)
            )
              throw lost();
            const key = this.key;
            const message = [
              PROTOCOL,
              relayOrigin,
              frame.nonce,
              key,
              this.identity.room,
              this.session,
            ].join("\n");
            void this.sign(sodium.from_string(message))
              .then((signature) =>
                socket.send(
                  JSON.stringify({
                    type: "register",
                    key,
                    room: this.identity.room,
                    session: this.session,
                    signature: hex(signature),
                  }),
                ),
              )
              .catch(() => this.closeSocket(socket));
          } else if (frame.type === "registered") {
            if (
              frame.protocol !== PROTOCOL ||
              frame.key !== this.key ||
              frame.session !== this.session
            )
              throw lost();
          } else if (frame.type === "peers") {
            const decision = hostSnapshotDecision(
              frame.peers,
              this.identity.host,
              this.hostSession,
              this.hostMissingSince,
              Date.now(),
            );
            silent = decision.action === "lost" || decision.action === "absent" ? "computer" : null;
            if (decision.action === "lost") throw lost();
            if (!silent) this.trouble = null;
            this.clearHostMissingTimer();
            if (decision.action === "absent") {
              // Host gone from the roster: hold the link for the grace
              // window, then let the timer's close run the normal
              // reconnect path if the host never came back.
              this.hostMissingSince = decision.missingSinceMs;
              this.armHostMissingTimer(decision.missingSinceMs);
            } else {
              this.hostMissingSince = 0;
              if (decision.action === "changed") {
                this.reportDiagnostic("relay_host_session_changed");
                // The ephemeral packet keys bind both relay session IDs.
                // Retain approval, but reconnect and exchange fresh keys before
                // sending requests to a restarted host.
                throw lost();
              }
              this.hostSession = decision.session;
            }
            if (!settled) {
              settled = true;
              clearTimeout(timer);
              resolve();
            }
          } else if (frame.type === "message") {
            try {
              this.receive(frame);
            } catch {
              // Invalid ciphertext, stale packets and replays are dropped;
              // they cannot terminate the approved host's connection.
            }
          } else if (frame.type === "error") {
            const request = this.pending.get(frame.id);
            if (request) request.reject(lost());
            else {
              // Mux relay sends have their own IDs, outside the request map.
              // An error for one means a packet was dropped; reset the session
              // so active mux operations fail instead of continuing across a gap.
              this.reportDiagnostic("relay_error");
              throw lost();
            }
          }
        } catch {
          clearTimeout(timer);
          if (!settled) {
            settled = true;
            reject(lost());
          }
          this.closeSocket(socket);
        }
      };
      socket.onerror = () => {
        this.reportDiagnostic("relay_error");
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          reject(lost());
        }
        this.closeSocket(socket);
      };
      socket.onclose = (event) => {
        clearTimeout(timer);
        if (!settled) {
          settled = true;
          reject(lost());
        }
        if (this.socket !== socket) return;
        this.reportDiagnostic("relay_socket_closed", {
          close_code: event.code,
          close_reason: closeReasonForCode(event.code),
        });
        this.clearHostMissingTimer();
        this.hostMissingSince = 0;
        this.resetPacketSession();
        this.trouble = this.canReconnect() ? silent : "expired";
        if (!this.closed) {
          if (this.versionGate) {
            this.onState("version-gate", undefined, this.versionGate);
            return;
          }
          this.onState("offline", this.pairingCode);
          if (this.canReconnect() && !this.retry) {
            this.reconnectCount += 1;
            this.reportDiagnostic("relay_reconnecting", {
              retry_count: this.reconnectCount,
            });
            const delayMs = this.immediateReconnect ? 0 : 3000;
            this.immediateReconnect = false;
            this.retry = setTimeout(() => {
              this.retry = null;
              // A closed handshake can still be waiting on WebCrypto. Let it
              // settle before starting the replacement; otherwise this retry
              // merely joins the doomed handshake and no later retry remains.
              const opening = this.opening;
              void (async () => {
                if (opening) await opening.catch(() => undefined);
                if (this.closed) return;
                if (this.canReconnect()) return void (await this.connect().catch(() => undefined));
                this.trouble = "expired"; // it ran out between two tries
                this.onState("offline", this.pairingCode);
              })();
            }, delayMs);
          }
        }
      };
    });
    const hostSession = this.hostSession;
    const phoneSession = this.session;
    const ephemeral = sodium.crypto_box_keypair();
    const pq = mlkem768Keygen();
    const pqPublicKeyB64 = base64(pq.publicKey);
    let response: Json;
    let outgoing: Uint8Array;
    let incoming: Uint8Array;
    let negotiatedPq: string | null = null;
    try {
      for (;;) {
        if (!this.identity.approved && this.identity.expires < Date.now() / 1000)
          throw new Error(
            "This QR code expired before approval. Create a new one on your computer.",
          );
        this.onState(
          this.identity.approved ? "connecting" : "approval",
          this.pairingCode,
        );
        try {
          response = await this.request(
            "phone_session",
            {
              public_key: hex(ephemeral.publicKey),
              ...phoneLocaleHello(),
              api_version: APP_API_VERSION,
              min_host_api: MIN_HOST_API,
              pq_kem: PQ_KEM,
              pq_public_key: pqPublicKeyB64,
              mux: true,
              mux_max_batch: MUX_MAX_BATCH_BYTES,
              frame_compression: supportsPhoneFrameCompression(),
              max_chunk: PHONE_FRAME_CHUNK_BYTES,

              coalesce_reads: true,
              zero_body_autorun: true,
              one_message: true,
            },
            undefined,
            this.identity.approved ? 15000 : 3000,
          );
          break;
        } catch (error) {
          if (
            this.identity.approved ||
            socket.readyState !== WebSocket.OPEN ||
            this.closed
          ) {
            if (socket.readyState === WebSocket.OPEN) silent = "computer"; // it is there and says nothing
            throw error;
          }
        }
      }
      const helloGate = evaluateVersionGate(response);
      const gate =
        response.error_code === "app_too_old" && helloGate.outcome !== "app-too-old"
          ? { ...helloGate, outcome: "app-too-old" as const }
          : helloGate;
      if (gate.outcome !== "compatible") {
        this.versionGate = gate;
        this.onState("version-gate", undefined, gate);
        sodium.memzero(ephemeral.privateKey);
        pq.secretKey.fill(0);
        this.closeSocket(socket);
        return;
      }
      this.hostFeatures = gate.features;
      if (response.protocol !== PHONE_PROTOCOL || !KEY.test(response.public_key))
        throw lost();

      const hostX25519Pk = sodium.from_hex(response.public_key);
      const offersPq = "pq_kem" in response || "pq_ciphertext" in response;
      const shared = offersPq
        ? sodium.crypto_scalarmult(ephemeral.privateKey, hostX25519Pk)
        : sodium.crypto_box_beforenm(hostX25519Pk, ephemeral.privateKey);
      try {
        if (offersPq) {
          if (response.pq_kem !== PQ_KEM || typeof response.pq_ciphertext !== "string") {
            throw lost();
          }
          const pqCt = unbase64(response.pq_ciphertext);
          if (
            pqCt.byteLength !== MLKEM768_CT_BYTES ||
            base64(pqCt) !== response.pq_ciphertext
          ) {
            throw lost();
          }
          const pqShared = mlkem768Decapsulate(pqCt, pq.secretKey);
          try {
            const derived = await sessionKeysPQ(
              pqShared,
              shared,
              hostSession,
              phoneSession,
              hostX25519Pk,
              ephemeral.publicKey,
              pq.publicKey,
              pqCt,
            );
            outgoing = derived.outgoing;
            incoming = derived.incoming;
            negotiatedPq = PQ_KEM;
          } finally {
            pqShared.fill(0);
          }
        } else {
          const binding = join(
            sodium.from_string(PHONE_PROTOCOL),
            sodium.from_hex(hostSession + phoneSession),
          );
          outgoing = await sha256(join(shared, binding, sodium.from_string("phone-to-host")));
          incoming = await sha256(join(shared, binding, sodium.from_string("host-to-phone")));
        }
      } finally {
        sodium.memzero(shared);
      }
    } finally {
      sodium.memzero(ephemeral.privateKey);
      pq.secretKey.fill(0);
    }

    this.frameCompression =
      supportsPhoneFrameCompression() && response.frame_compression === true;
    this.chunkSize =
      Number.isSafeInteger(response.chunk_size) &&
      response.chunk_size >= LEGACY_CHUNK &&
      response.chunk_size <= PHONE_FRAME_CHUNK_BYTES
        ? response.chunk_size
        : LEGACY_CHUNK;
    this.zeroBodyAutorun = response.zero_body_autorun === true;
    this.oneMessage = response.one_message === true;
    this.slots.configure(response.request_lanes);
    if (this.closed || this.socket !== socket || socket.readyState !== WebSocket.OPEN ||
        this.hostSession !== hostSession || this.session !== phoneSession) {
      sodium.memzero(outgoing);
      sodium.memzero(incoming);
      throw lost();
    }
    this.outgoing = outgoing;
    this.incoming = incoming;
    this.pqKem = negotiatedPq;
    this.wire = new WireSequence();
    this.received = new ReplySequenceWindow();
    this.pace = new SendPace();
    if (response.mux === true && negotiatedPq === PQ_KEM) {
      const batch =
        Number.isSafeInteger(response.mux_max_batch) && response.mux_max_batch >= 4096
          ? Math.min(response.mux_max_batch, MUX_MAX_BATCH_BYTES)
          : MUX_MAX_BATCH_BYTES;
      this.mux = true;
      this.muxMaxBatch = batch;
      this.muxPump = new MuxOutboundPump({
        key: outgoing,
        maxBatch: batch,
        pace: this.pace,
        isOpen: () =>
          !this.closed &&
          this.socket === socket &&
          socket.readyState === WebSocket.OPEN &&
          this.outgoing === outgoing,
        sendCiphertext: (ciphertext) => {
          const frame = JSON.stringify({
            type: "send",
            to: this.identity.host,
            id: randomId(),
            ciphertext,
          });
          if (frame.length > PHONE_RELAY_MAX_FRAME_BYTES) {
            throw new Error("PhoneLink relay frame exceeds its 512 KiB limit.");
          }
          socket.send(frame);
        },
        onError: () => {
          if (this.socket === socket) this.closeSocket(socket);
        },
      });
      this.syncPhoneWsFlag(true);
    } else {
      this.mux = false;
      this.muxPump = null;
      this.syncPhoneWsFlag(false);
    }
    this.identity.approved = true;
    if (typeof response.computer_name === "string" && response.computer_name.trim())
      this.identity.computerName = response.computer_name.trim().slice(0, 80);
    this.identity.lastSeen = Date.now();
    this.reconnectCount = 0;
    this.reportDiagnostic("relay_socket_opened");
    let saved = true;
    try {
      localStorage.setItem(STORAGE, JSON.stringify(this.identity));
      sessionStorage.removeItem(PENDING);
    } catch {
      saved = false;
    }
    if (saved) void pruneKeys(this.identity.id);
    this.onState(saved ? "connected" : "temporary", this.pairingCode);
  }

  private receive(frame: Json) {
    if (frame.from !== this.identity.host) return;
    if (
      frame.session !== this.hostSession ||
      !ID.test(frame.id) ||
      typeof frame.ciphertext !== "string" ||
      frame.ciphertext.length > PHONE_RELAY_MAX_CIPHERTEXT_CHARS
    )
      throw lost();
    const encrypted = unbase64(frame.ciphertext);
    if (isKmxPacket(encrypted)) {
      const incoming = this.incoming;
      const received = this.received;
      if (!this.mux || !incoming) return;
      this.muxRecvChain = this.muxRecvChain
        .then(() => this.receiveMuxPacket(encrypted, incoming, received))
        .catch(() => undefined);
      return;
    }
    const plaintext = sodium.crypto_box_open_easy_afternm(
      encrypted.slice(24),
      encrypted.slice(0, 24),
      this.hostBox as Uint8Array,
    );
    const body = JSON.parse(sodium.to_string(plaintext));
    const now = Math.floor(Date.now() / 1000);
    if (
      body.v !== 1 ||
      body.from !== this.identity.host ||
      body.to !== this.key ||
      body.from_session !== this.hostSession ||
      body.to_session !== this.session ||
      body.room !== this.roomHash ||
      body.id !== frame.id ||
      !Number.isSafeInteger(body.sent_at) ||
      !Number.isSafeInteger(body.expires_at) ||
      body.sent_at > now + 30 ||
      body.expires_at < now ||
      body.expires_at <= body.sent_at ||
      body.expires_at > body.sent_at + 60
    )
      throw lost();
    // Expiries are constrained to the next 90 seconds; scanning these bounded
    // buckets keeps per-frame work independent of the number of replay IDs.
    for (const [expiry, ids] of this.seenByExpiry) {
      if (expiry >= now) continue;
      for (const id of ids) this.seen.delete(id);
      this.seenByExpiry.delete(expiry);
    }
    if (this.seen.has(body.id) || this.seen.size >= 4096) throw lost();
    this.seen.set(body.id, body.expires_at);
    const expiring = this.seenByExpiry.get(body.expires_at) ?? new Set<string>();
    expiring.add(body.id);
    this.seenByExpiry.set(body.expires_at, expiring);
    const payload = body.payload;
    if (body.kind !== "response" || !payload) throw lost();
    const pending = this.pending.get(payload.reply_to);
    if (!pending || payload.method !== pending.method) return;
    this.noteHostSeen();
    if (payload.error) {
      pending.reject(
        new Error(
          "Your computer refused this app request. Check PhoneLink there.",
        ),
      );
      // An authenticated transport failure can mean the computer invalidated
      // this packet session after a roster gap. Re-handshake before later
      // requests; never automatically replay a possibly applied operation.
      if (payload.error === "failed" &&
          (pending.method === "phone_http" || pending.method === "phone_diagnostic")) {
        this.closeSocket();
      }
    } else if (payload.result && typeof payload.result === "object")
      pending.resolve(payload.result);
    else pending.reject(lost());
  }

  private async send(kind: string, payload: Json, id: string) {
    const now = Math.floor(Date.now() / 1000);
    const body = {
      v: 1,
      from: this.key,
      to: this.identity.host,
      from_session: this.session,
      to_session: this.hostSession,
      room: this.roomHash,
      id,
      sent_at: now,
      expires_at: now + 30,
      kind,
      payload,
    };
    const nonce = sodium.randombytes_buf(24);
    const ciphertext = base64(
      join(
        nonce,
        sodium.crypto_box_easy_afternm(
          sodium.from_string(JSON.stringify(body)),
          nonce,
          this.hostBox as Uint8Array,
        ),
      ),
    );
    const socket = this.socket;
    const job = this.sending
      .catch(() => undefined)
      .then(async () => {
        if (socket !== this.socket || socket?.readyState !== WebSocket.OPEN)
          throw lost();
        const delay = this.pace.next(performance.now());
        if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
        if (socket !== this.socket || socket?.readyState !== WebSocket.OPEN)
          throw lost();
        const frame = JSON.stringify({
          type: "send",
          to: this.identity.host,
          id,
          ciphertext,
        });
        if (frame.length > PHONE_RELAY_MAX_FRAME_BYTES)
          throw new Error("PhoneLink relay frame exceeds its 512 KiB limit.");
        socket.send(frame);
      });
    this.sending = job;
    return job;
  }

  private async request(
    method: string,
    arguments_: Json | (() => Promise<Json>),
    signal?: AbortSignal,
    timeout = 30000,
    lane: RequestLane = "normal",
  ): Promise<Json> {
    await this.slots.acquire(lane, signal);
    const id = randomId();
    let timer: ReturnType<typeof setTimeout>;
    let abort: () => void = () => {};
    try {
      if (signal?.aborted || this.closed) throw signal?.reason ?? lost();
      // A builder runs only once a slot is held, so seq follows wire order.
      const args =
        typeof arguments_ === "function" ? await arguments_() : arguments_;
      if (signal?.aborted || this.closed) throw signal?.reason ?? lost();
      return await new Promise<Json>((resolve, reject) => {
        this.pending.set(id, { method, resolve, reject });
        abort = () => {
          reject(signal?.reason ?? new DOMException("Aborted", "AbortError"));
          void this.send(
            "request_cancel",
            { reply_to: id, method },
            randomId(),
          ).catch(() => undefined);
        };
        signal?.addEventListener("abort", abort, { once: true });
        timer = setTimeout(() => {
          reject(lost());
          void this.send(
            "request_cancel",
            { reply_to: id, method },
            randomId(),
          ).catch(() => undefined);
        }, timeout);
        void this.send(
          "request",
          { method, arguments: args, timeout_ms: timeout },
          id,
        ).catch(reject);
      });
    } finally {
      clearTimeout(timer!);
      signal?.removeEventListener("abort", abort);
      this.pending.delete(id);
      this.slots.release(lane);
    }
  }

  private async packet(
    data: Json,
    signal?: AbortSignal,
    lane: RequestLane = "normal",
    timeout = 30000,
  ) {
    if (!this.outgoing || !this.incoming) throw lost();
    const outgoing = this.outgoing;
    const incoming = this.incoming;
    const received = this.received;
    // seq is assigned and encoded in one chain, so it matches wire order.
    const build = () =>
      this.wire.run(async (seq) => {
        if (this.outgoing !== outgoing) throw lost();
        const nonce = sodium.randombytes_buf(24);
        const encoded = await encodePhoneFrame(
          sodium.from_string(JSON.stringify({ ...data, seq })),
          this.frameCompression,
        );
        if (this.outgoing !== outgoing) throw lost();
        return {
          packet: base64(
            join(nonce, sodium.crypto_secretbox_easy(encoded, nonce, outgoing)),
          ),
        } as Json;
      });
    const response = await this.request(
      "phone_http",
      build,
      signal,
      timeout,
      lane,
    );
    const raw = unbase64(response.packet);
    const decrypted = sodium.crypto_secretbox_open_easy(
      raw.slice(24),
      raw.slice(0, 24),
      incoming,
    );
    const decoded = await decodePhoneFrame(decrypted, this.frameCompression);
    const result = JSON.parse(sodium.to_string(decoded));
    if (this.incoming !== incoming || this.received !== received || !received.accept(result.seq))
      throw lost();
    if (result.error) throw new Error(result.error);
    return result as Json;
  }

  private async receiveMuxPacket(
    raw: Uint8Array,
    incoming: Uint8Array,
    received: ReplySequenceWindow,
  ): Promise<void> {
    if (this.closed || !this.mux || this.incoming !== incoming) return;
    const { seq, frames } = await openMuxPacket(incoming, raw);
    if (this.closed || this.incoming !== incoming || this.received !== received) return;
    if (!received.accept(seq)) return;
    for (const frame of frames) {
      this.handleMuxFrame(frame);
    }
  }

  private handleMuxFrame(frame: { type: number; streamId: number; payload: Uint8Array }): void {
    const sid = frame.streamId;
    if (frame.type === FRAME_PONG) {
      if (this.wakeProbeToken !== null && hex(frame.payload) === this.wakeProbeToken) {
        this.clearWakeProbe();
      }
      return;
    }
    if (frame.type === FRAME_PING) {
      if (this.muxPump && frame.payload.byteLength <= 64) {
        this.muxPump.enqueue(
          { type: FRAME_PONG, streamId: sid, payload: new Uint8Array(frame.payload) },
          PRIORITY_HIGH,
        );
      }
      return;
    }
    if (frame.type === FRAME_CALL_RES) {
      const pending = this.muxCallPending.get(sid);
      if (!pending) return;
      this.muxCallPending.delete(sid);
      clearTimeout(pending.timer);
      pending.cleanupAbort();
      try {
        const result = JSON.parse(textDecoder.decode(frame.payload)) as CallResult;
        if (result && typeof result === "object" && typeof result.error === "string" && result.error) {
          pending.reject(new Error(result.error));
        } else {
          pending.resolve(result);
        }
      } catch {
        pending.reject(lost());
      }
      return;
    }
    if (frame.type === FRAME_HTTP_RES_HEAD) {
      const entry = this.muxHttpStreams.get(sid);
      if (!entry || entry.headResolved || entry.aborted) return;
      let status: number;
      let headers: [string, string][];
      let end: boolean;
      let body: Uint8Array;
      try {
        const decoded = decodeHeadPayload(frame.payload);
        status = Number(decoded.meta.st);
        headers = Array.isArray(decoded.meta.h) ? (decoded.meta.h as [string, string][]) : [];
        end = decoded.meta.e === true;
        body = decoded.body.byteLength ? new Uint8Array(decoded.body) : new Uint8Array(0);
      } catch {
        this.muxHttpStreams.delete(sid);
        entry.cleanupAbort();
        entry.headResolved = true;
        entry.rejectHead(lost());
        return;
      }
      entry.headResolved = true;
      if (body.byteLength > 0) entry.chunks.push(body);
      if (end) {
        entry.ended = true;
        this.muxHttpStreams.delete(sid);
      }
      if ([204, 205, 304].includes(status)) {
        entry.cleanupAbort();
        this.muxHttpStreams.delete(sid);
        if (!end && this.muxPump) {
          this.muxPump.enqueue(
            { type: FRAME_STREAM_RESET, streamId: sid, payload: textEncoder.encode("{}") },
            PRIORITY_HIGH,
          );
        }
        entry.resolveHead(new Response(null, { status, headers }));
        return;
      }
      const stream = new ReadableStream<Uint8Array>({
        start: (controller) => {
          entry.controller = controller;
          entry.pump();
        },
        pull: () => {
          entry.pump();
        },
        cancel: () => {
          if (entry.aborted) return;
          entry.aborted = true;
          entry.cleanupAbort();
          const stillOpen = this.muxHttpStreams.delete(sid);
          if (stillOpen && !entry.ended && this.muxPump) {
            this.muxPump.enqueue(
              { type: FRAME_STREAM_RESET, streamId: sid, payload: textEncoder.encode("{}") },
              PRIORITY_HIGH,
            );
          }
        },
      });
      entry.resolveHead(new Response(stream, { status, headers }));
      return;
    }
    if (frame.type === FRAME_HTTP_RES_DATA) {
      const entry = this.muxHttpStreams.get(sid);
      if (!entry || entry.aborted) return;
      try {
        const { data, end } = decodeDataPayload(frame.payload);
        if (data.byteLength > 0) entry.chunks.push(new Uint8Array(data));
        if (end) {
          entry.ended = true;
          this.muxHttpStreams.delete(sid);
        }
        entry.pump();
      } catch {
        this.muxHttpStreams.delete(sid);
        entry.cleanupAbort();
        entry.error = lost();
        entry.pump();
      }
      return;
    }
    if (frame.type === FRAME_STREAM_RESET) {
      const httpEntry = this.muxHttpStreams.get(sid);
      if (httpEntry) {
        this.muxHttpStreams.delete(sid);
        httpEntry.cleanupAbort();
        let message = "The app request failed.";
        try {
          const parsed = JSON.parse(textDecoder.decode(frame.payload)) as { err?: unknown };
          if (typeof parsed.err === "string" && parsed.err) message = parsed.err;
        } catch {
          // Use generic message.
        }
        const err = new Error(message);
        if (!httpEntry.headResolved) {
          httpEntry.headResolved = true;
          httpEntry.rejectHead(err);
        } else if (!httpEntry.ended) {
          httpEntry.error = err;
          httpEntry.pump();
        }
      }
      const wsEntry = this.muxWsStreams.get(sid);
      if (wsEntry) {
        this.muxWsStreams.delete(sid);
        clearTimeout(wsEntry.openTimer);
        wsEntry.socket._handleError();
        wsEntry.socket._handleClose(1006, "Stream reset");
      }
      return;
    }
    if (frame.type === FRAME_WS_OPENED) {
      const wsEntry = this.muxWsStreams.get(sid);
      if (wsEntry) {
        clearTimeout(wsEntry.openTimer);
        wsEntry.socket._handleOpen();
      }
      return;
    }
    if (frame.type === FRAME_WS_MSG) {
      const wsEntry = this.muxWsStreams.get(sid);
      if (!wsEntry) return;
      try {
        const { kind, fin, data } = decodeWsMsgPayload(frame.payload);
        if (wsEntry.fragKind !== null && wsEntry.fragKind !== kind) {
          wsEntry.fragKind = null;
          wsEntry.fragChunks.length = 0;
          wsEntry.fragBytes = 0;
          return;
        }
        if (wsEntry.fragBytes + data.byteLength > WS_MAX_MESSAGE_BYTES) {
          this.muxWsStreams.delete(sid);
          wsEntry.socket._handleError();
          wsEntry.socket._handleClose(1009, "Message too big");
          if (this.muxPump) {
            this.muxPump.enqueue(
              { type: FRAME_WS_CLOSE, streamId: sid, payload: encodeWsClosePayload(1009, "Message too big") },
              PRIORITY_HIGH,
            );
          }
          return;
        }
        if (!fin) {
          wsEntry.fragKind = kind;
          wsEntry.fragChunks.push(new Uint8Array(data));
          wsEntry.fragBytes += data.byteLength;
          return;
        }
        let full: Uint8Array;
        if (wsEntry.fragKind !== null) {
          wsEntry.fragChunks.push(new Uint8Array(data));
          full = join(...wsEntry.fragChunks);
          wsEntry.fragKind = null;
          wsEntry.fragChunks.length = 0;
          wsEntry.fragBytes = 0;
        } else {
          full = new Uint8Array(data);
        }
        if (kind === WS_MSG_TEXT) {
          wsEntry.socket._handleMessage(textDecoder.decode(full));
        } else {
          wsEntry.socket._handleMessage(full);
        }
      } catch {
        // Drop malformed frame.
      }
      return;
    }
    if (frame.type === FRAME_WS_CLOSE) {
      const wsEntry = this.muxWsStreams.get(sid);
      if (!wsEntry) return;
      this.muxWsStreams.delete(sid);
      clearTimeout(wsEntry.openTimer);
      const { code, reason } = decodeWsClosePayload(frame.payload);
      wsEntry.socket._handleClose(code, reason);
    }
  }

  // One call op (open, tick or close) over the encrypted session, at high priority.
  // A failure rejects with the broker's stable code (call_busy, ...).
  async callPacket(data: CallPacket, signal?: AbortSignal): Promise<CallResult> {
    // Bridge readiness can take ten seconds; teardown is capped at five.
    // Leave relay headroom for those operations without extending media stalls.
    const timeout = data.op === "call_open" ? 15_000 : data.op === "call_close" ? 8_000 : 3_000;
    if (this.mux && this.muxPump) {
      if (signal?.aborted) throw signal.reason ?? new DOMException("Aborted", "AbortError");
      const streamId = this.nextMuxStreamId++;
      const pump = this.muxPump;
      return await new Promise<CallResult>((resolve, reject) => {
        const onAbort = () => {
          const entry = this.muxCallPending.get(streamId);
          if (!entry) return;
          this.muxCallPending.delete(streamId);
          clearTimeout(entry.timer);
          pump.discardStream(streamId);
          reject(signal?.reason ?? new DOMException("Aborted", "AbortError"));
        };
        const timer = setTimeout(() => {
          const entry = this.muxCallPending.get(streamId);
          if (!entry) return;
          this.muxCallPending.delete(streamId);
          entry.cleanupAbort();
          pump.discardStream(streamId);
          reject(lost());
        }, timeout);
        const entry: MuxCallEntry = {
          resolve,
          reject,
          timer,
          cleanupAbort: () => signal?.removeEventListener("abort", onAbort),
        };
        this.muxCallPending.set(streamId, entry);
        signal?.addEventListener("abort", onAbort, { once: true });
        try {
          pump.enqueue(
            {
              type: FRAME_CALL_REQ,
              streamId,
              payload: textEncoder.encode(JSON.stringify(data)),
            },
            PRIORITY_HIGH,
          );
        } catch (error) {
          this.muxCallPending.delete(streamId);
          clearTimeout(timer);
          entry.cleanupAbort();
          reject(error instanceof Error ? error : lost());
        }
      });
    }
    return (await this.packet(data, signal, "call", timeout)) as CallResult;
  }

  phoneMuxPacket(data: Json, signal?: AbortSignal, lane: RequestLane = "stream", timeout = 30000): Promise<Json> {
    return this.packet(data, signal, lane, timeout);
  }

  private async fetchMux(path: string, init: RequestInit): Promise<Response> {
    const signal = init.signal ?? undefined;
    if (signal?.aborted) throw signal.reason ?? new DOMException("Aborted", "AbortError");
    const pump = this.muxPump;
    const session = this.incoming;
    if (!this.mux || !pump || !session) throw lost();
    const request = new Request(new URL(path, location.origin), init);
    const body = new Uint8Array(await request.arrayBuffer());
    if (body.byteLength > MAX_BODY) {
      throw new Error("PhoneLink uploads are limited to 8 MB.");
    }
    if (signal?.aborted) throw signal.reason ?? new DOMException("Aborted", "AbortError");
    if (this.closed || !this.mux || this.incoming !== session || this.muxPump !== pump) {
      throw lost();
    }
    const streamId = this.nextMuxStreamId++;
    const headers = Array.from(request.headers);
    return await new Promise<Response>((resolveHead, rejectHead) => {
      const headTimer = setTimeout(() => cancel(lost()), 60_000);
      const entry: MuxHttpEntry = {
        streamId,
        headResolved: false,
        resolveHead: (response) => {
          clearTimeout(headTimer);
          resolveHead(response);
        },
        rejectHead,
        chunks: [],
        ended: false,
        error: null,
        controller: null,
        consumedSinceUpdate: 0,
        aborted: false,
        cleanupAbort: () => {
          clearTimeout(headTimer);
          signal?.removeEventListener("abort", onAbort);
        },
        pump: () => {
          const controller = entry.controller;
          if (!controller || entry.aborted) return;
          while (entry.chunks.length > 0 && (controller.desiredSize ?? 1) > 0) {
            const chunk = entry.chunks.shift()!;
            controller.enqueue(chunk);
            entry.consumedSinceUpdate += chunk.byteLength;
            if (
              !entry.ended &&
              entry.consumedSinceUpdate >= MUX_WINDOW_REFILL &&
              this.muxPump === pump
            ) {
              const credit = entry.consumedSinceUpdate;
              entry.consumedSinceUpdate = 0;
              pump.enqueue(
                { type: FRAME_WINDOW_UPDATE, streamId, payload: encodeWindowUpdate(credit) },
                PRIORITY_HIGH,
              );
            }
          }
          if (entry.chunks.length === 0) {
            if (entry.error) {
              entry.cleanupAbort();
              controller.error(entry.error);
              entry.controller = null;
            } else if (entry.ended) {
              entry.cleanupAbort();
              controller.close();
              entry.controller = null;
            }
          }
        },
      };
      const cancel = (err: Error) => {
        if (entry.aborted) return;
        entry.aborted = true;
        entry.cleanupAbort();
        const stillOpen = this.muxHttpStreams.delete(streamId);
        if (stillOpen && !entry.ended && this.muxPump === pump) {
          pump.discardStream(streamId);
          pump.enqueue(
            { type: FRAME_STREAM_RESET, streamId, payload: textEncoder.encode("{}") },
            PRIORITY_HIGH,
          );
        }
        if (!entry.headResolved) {
          entry.headResolved = true;
          rejectHead(err);
        } else if (entry.controller) {
          entry.controller.error(err);
          entry.controller = null;
        }
      };
      const onAbort = () => {
        const reason = signal?.reason ?? new DOMException("Aborted", "AbortError");
        cancel(reason instanceof Error ? reason : new Error(String(reason)));
      };
      this.muxHttpStreams.set(streamId, entry);
      signal?.addEventListener("abort", onAbort, { once: true });
      try {
        const inlineHead = encodeHeadPayload(
          { m: request.method, p: path, h: headers, s: body.byteLength, e: true },
          body,
        );
        if (9 + inlineHead.byteLength <= this.muxMaxBatch) {
          pump.enqueue(
            { type: FRAME_HTTP_REQ, streamId, payload: inlineHead },
            PRIORITY_NORMAL,
          );
        } else {
          const headOnly = encodeHeadPayload({
            m: request.method,
            p: path,
            h: headers,
            s: body.byteLength,
            e: false,
          });
          pump.enqueue(
            { type: FRAME_HTTP_REQ, streamId, payload: headOnly },
            PRIORITY_NORMAL,
          );
          const maxChunk = Math.min(MUX_MAX_CHUNK_BYTES, this.muxMaxBatch - 16);
          for (let offset = 0; offset < body.byteLength; offset += maxChunk) {
            const slice = body.subarray(offset, offset + maxChunk);
            const end = offset + slice.byteLength >= body.byteLength;
            pump.enqueue(
              { type: FRAME_HTTP_REQ_BODY, streamId, payload: encodeDataPayload(slice, end) },
              PRIORITY_NORMAL,
            );
          }
        }
      } catch (error) {
        cancel(error instanceof Error ? error : lost());
      }
    });
  }

  openWebSocket(url: string, enginePath: string): MuxWebSocket {
    return new MuxWebSocket(url, (ws) => {
      void (async () => {
        try {
          await this.connect();
        } catch {
          ws._handleError();
          ws._handleClose(1006, "Connection failed");
          return;
        }
        if (ws.readyState >= 2) return;
        const pump = this.muxPump;
        if (!this.mux || !pump) {
          this.syncPhoneWsFlag(false);
          ws._handleError();
          ws._handleClose(1006, "WebSocket mux unavailable");
          return;
        }
        const streamId = this.nextMuxStreamId++;
        const openTimer = setTimeout(() => {
          ws._handleError();
          ws.close(1006, "Terminal connection timed out");
        }, 15_000);
        const entry: MuxWsEntry = {
          streamId,
          socket: ws,
          openTimer,
          fragKind: null,
          fragChunks: [],
          fragBytes: 0,
        };
        this.muxWsStreams.set(streamId, entry);
        ws._bind(
          (data) => {
            if (this.muxPump !== pump || !this.muxWsStreams.has(streamId)) return;
            const kind = typeof data === "string" ? WS_MSG_TEXT : WS_MSG_BINARY;
            const bytes = typeof data === "string" ? textEncoder.encode(data) : data;
            const maxPart = Math.min(MUX_MAX_CHUNK_BYTES, this.muxMaxBatch - 16) - 1;
            if (bytes.byteLength === 0) {
              pump.enqueue(
                { type: FRAME_WS_MSG, streamId, payload: encodeWsMsgPayload(kind, bytes, true) },
                PRIORITY_HIGH,
              );
              return;
            }
            for (let offset = 0; offset < bytes.byteLength; offset += maxPart) {
              const part = bytes.subarray(offset, offset + maxPart);
              const fin = offset + part.byteLength >= bytes.byteLength;
              pump.enqueue(
                { type: FRAME_WS_MSG, streamId, payload: encodeWsMsgPayload(kind, part, fin) },
                PRIORITY_HIGH,
              );
            }
          },
          (code, reason) => {
            clearTimeout(openTimer);
            const removed = this.muxWsStreams.delete(streamId);
            if (removed && this.muxPump === pump) {
              pump.enqueue(
                { type: FRAME_WS_CLOSE, streamId, payload: encodeWsClosePayload(code, reason) },
                PRIORITY_HIGH,
              );
            }
          },
        );
        try {
          pump.enqueue(
            {
              type: FRAME_WS_OPEN,
              streamId,
              payload: textEncoder.encode(JSON.stringify({ p: enginePath })),
            },
            PRIORITY_HIGH,
          );
        } catch {
          this.muxWsStreams.delete(streamId);
          clearTimeout(openTimer);
          ws._handleError();
          ws._handleClose(1006, "Failed to open stream");
        }
      })();
    });
  }

  async fetch(path: string, init: RequestInit = {}): Promise<Response> {
    await this.connect();
    if (this.mux && this.muxPump) {
      return this.fetchMux(path, init);
    }
    const signal = init.signal ?? undefined;
    const session = this.incoming;
    const release = await this.httpExchanges.acquire(signal);
    let cancel = async () => { release(); };
    try {
      const packet = (data: Json, lane: RequestLane = "normal") => {
        if (signal?.aborted) throw signal.reason;
        if (this.closed || this.incoming !== session) throw lost();
        return this.packet(data, signal, lane);
      };
      const request = new Request(new URL(path, location.origin), init);
      const body = new Uint8Array(await request.arrayBuffer());
      if (body.length > MAX_BODY)
        throw new Error("PhoneLink uploads are limited to 8 MB.");
      const id = randomId();
      let cancelling: Promise<void> | null = null;
      cancel = () => {
        signal?.removeEventListener("abort", cancel);
        return cancelling ??= (this.incoming === session && !this.closed
          ? this.packet({ op: "cancel", id }).then(() => undefined)
          : Promise.resolve()).catch(() => {
            // An unacknowledged cancel may still occupy the computer's bound.
            // Retire this packet session so all its exchanges are invalidated.
            if (this.incoming === session) this.closeSocket();
          }).finally(release);
      };
      signal?.addEventListener("abort", cancel, { once: true });
      // A read can wait on the computer for many seconds. Once this response is an
      // event stream, or a read had to wait, its reads use the stream lane (#2021).
      // A terminal poll waits there for up to ten seconds by design, so it starts in that lane (#2053).
      let waits = TERMINAL_POLL.test(path);
      const lane = (): RequestLane => waits && this.slots.limitFor("stream") > 0 ? "stream" : "normal";
      const read = async () => {
        const event = await packet({ op: "read", id }, lane());
        if (event.type === "waiting") waits = true;
        return event;
      };
      const start = {
        op: "start",
        id,
        method: request.method,
        path,
        headers: Array.from(request.headers),
        size: body.length,
      };
      let first: Json;
      // A small request is one message (#2033): start carries the whole body and its
      // reply is the first response event. Half a chunk leaves room for the address
      // and the headers in the same message.
      if (this.oneMessage && body.length <= this.chunkSize / 2) {
        first = await packet({ ...start, read: true, ...(body.length ? { data: base64(body) } : {}) }, lane());
        if (first.type === "waiting") waits = true;
      } else {
        await packet(start);
        for (let offset = 0; offset < body.length; offset += this.chunkSize)
          await packet(
            {
              op: "write",
              id,
              offset,
              data: base64(body.slice(offset, offset + this.chunkSize)),
            },
          );
        if (body.length > 0 || !this.zeroBodyAutorun)
          await packet({ op: "run", id });
        first = await read();
      }
      while (first.type === "waiting") first = await read();
      if (first.type !== "headers") throw lost();
      waits ||= Array.isArray(first.headers) && first.headers.some(
        (header: unknown) =>
          Array.isArray(header) &&
          String(header[0]).toLowerCase() === "content-type" &&
          String(header[1]).toLowerCase().startsWith("text/event-stream"),
      );
      const cleanup = () => {
        signal?.removeEventListener("abort", cancel);
        release();
      };
      const initialData = typeof first.data === "string" ? unbase64(first.data) : null;
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          if (initialData?.byteLength) controller.enqueue(initialData);
          if (first.end === true) {
            cleanup();
            controller.close();
          }
        },
        async pull(controller) {
          try {
            let event: Json;
            do {
              event = await read();
            } while (event.type === "waiting");
            if (event.type === "data") {
              controller.enqueue(unbase64(event.data));
              if (event.end === true) {
                cleanup();
                controller.close();
              }
            } else if (event.type === "end") {
              cleanup();
              controller.close();
            } else throw new Error(event.error ?? "The app request failed.");
          } catch (error) {
            void cancel();
            controller.error(error);
          }
        },
        cancel() {
          return cancel();
        },
      });
      if ([204, 205, 304].includes(first.status)) {
        await stream.cancel();
        return new Response(null, {
          status: first.status,
          headers: first.headers,
        });
      }
      return new Response(stream, {
        status: first.status,
        headers: first.headers,
      });
    } catch (error) {
      void cancel();
      throw error;
    }
  }

  /** Intercept only this app's engine fetch and WebSocket paths. */
  installFetch(): () => void {
    const originalFetch = window.fetch.bind(window);
    const replacementFetch: typeof fetch = async (input, init) => {
      const request =
        input instanceof Request
          ? new Request(input, init)
          : new Request(new URL(String(input), location.href), init);
      const url = new URL(request.url);
      if (url.origin === location.origin && url.pathname === "/api/config")
        return Response.json(
          { engine_url: "/engine", token: "" },
          { headers: { "Cache-Control": "no-store" } },
        );
      if (
        url.origin === location.origin &&
        url.pathname.startsWith("/engine/")
      ) {
        const body = ["GET", "HEAD"].includes(request.method)
          ? undefined
          : await request.arrayBuffer();
        return this.fetch(url.pathname.slice(7) + url.search, {
          method: request.method,
          headers: request.headers,
          body,
          signal: request.signal,
        });
      }
      return originalFetch(request);
    };
    const NativeWebSocket = window.WebSocket;
    const replacementWebSocket = Object.assign(new Proxy(NativeWebSocket, {
      construct: (target, args, newTarget) => {
        const url = String(args[0]);
        const parsed = new URL(url, location.href);
        const sameHost = parsed.host === location.host &&
          (parsed.protocol === location.protocol ||
            (parsed.protocol === "wss:" && location.protocol === "https:") ||
            (parsed.protocol === "ws:" && location.protocol === "http:"));
        if (sameHost && /^\/engine\/sessions\/[^/]+\/code\/terminal$/.test(parsed.pathname)) {
          return this.mux
            ? this.openWebSocket(parsed.toString(), parsed.pathname.slice(7) + parsed.search)
            : new PhoneMuxWebSocket(this, url);
        }
        return Reflect.construct(target, args, newTarget);
      },
    }), { phoneMux: true });
    window.fetch = replacementFetch;
    window.WebSocket = replacementWebSocket;
    this.wsShimInstalled = true;
    this.syncPhoneWsFlag(true);
    return () => {
      if (window.fetch === replacementFetch) window.fetch = originalFetch;
      if (window.WebSocket === replacementWebSocket) window.WebSocket = NativeWebSocket;
      if (this.wsShimInstalled) {
        this.wsShimInstalled = false;
        delete (window as Window & { __KOLLAB_PHONE_WS__?: boolean }).__KOLLAB_PHONE_WS__;
      }
    };
  }

  close() {
    this.httpExchanges.reset();
    this.closed = true;
    this.diagnosticQueue = [];
    this.seen.clear();
    this.seenByExpiry.clear();
    if (this.retry) {
      clearTimeout(this.retry);
      this.retry = null;
    }
    this.clearWakeProbe();
    this.clearHostMissingTimer();
    this.hostMissingSince = 0;
    this.closeSocket();
    for (const key of [
      this.hostBox,
      this.incoming,
      this.outgoing,
      this.signer instanceof Uint8Array ? this.signer : null,
    ])
      if (key) sodium.memzero(key);
  }
}
