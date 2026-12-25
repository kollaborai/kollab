"""Post-quantum hybrid key exchange and binary multiplexed framing for PhoneLink.

Implements:
- FIPS 203 ML-KEM-768 + X25519 hybrid session key derivation (#2052)
- Single-encrypted KMX1 binary multiplexed framing with O(1) sliding replay window (#2051, #2058)
- Priority coalescing outbound pump paced within the live relay's rate and backplane caps (#2051)
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import io
import json
import secrets
import struct
import time
import zlib
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from nacl.secret import SecretBox

MUX_MAGIC = b"KMX1"
PQ_KEM = "ml-kem-768"
MLKEM768_PK_BYTES = 1184
MLKEM768_CT_BYTES = 1088
MLKEM768_SS_BYTES = 32
X25519_KEY_BYTES = 32
PQ_KEY_DOMAIN = b"kollab-phonelink/1:x25519-mlkem768\n"

# Raw batch ceiling: 34 KiB + 53 B KMX1 header/nonce/MAC/seq/flags = 34,869 B ->
# 46,492 base64 chars, staying safely below the relay's 48 KiB cross-worker cap
# even for incompressible payloads such as phone-app.js.gz.
MUX_MAX_BATCH_BYTES = 34 * 1024
MUX_MAX_CHUNK_BYTES = 32 * 1024
MUX_MAX_DECOMPRESSED_BYTES = 256 * 1024
MUX_COMPRESSION_THRESHOLD = 256
MUX_INITIAL_WINDOW = 256 * 1024
MUX_MAX_STREAMS = 64
MUX_MAX_QUEUED_BYTES = 24 * 1024 * 1024
MUX_PACE_BURST = 12.0
MUX_PACE_RATE = 8.0

MUX_FLAG_GZIP = 0x01

FRAME_HTTP_REQ = 0x01
FRAME_HTTP_REQ_BODY = 0x02
FRAME_HTTP_RES_HEAD = 0x03
FRAME_HTTP_RES_DATA = 0x04
FRAME_STREAM_RESET = 0x05
FRAME_WINDOW_UPDATE = 0x06
FRAME_WS_OPEN = 0x07
FRAME_WS_OPENED = 0x08
FRAME_WS_MSG = 0x09
FRAME_WS_CLOSE = 0x0A
FRAME_CALL_REQ = 0x0B
FRAME_CALL_RES = 0x0C
FRAME_DIAG = 0x0D
FRAME_PING = 0x0E
FRAME_PONG = 0x0F

_VALID_FRAME_TYPES = frozenset(range(FRAME_HTTP_REQ, FRAME_PONG + 1))

WS_MSG_TEXT = 1
WS_MSG_BINARY = 2
WS_MSG_FIN = 0x80
WS_MAX_MESSAGE_BYTES = 1024 * 1024

PRIORITY_HIGH = 0
PRIORITY_NORMAL = 1
PRIORITY_BULK = 2

_SUBFRAME_HEADER = struct.Struct(">BII")
_SEQ_FLAGS = struct.Struct(">QB")
_U32 = struct.Struct(">I")
_U16 = struct.Struct(">H")


@dataclass(frozen=True, slots=True)
class MuxFrame:
    """One logical multiplexed sub-frame inside a KMX1 packet."""

    type: int
    stream_id: int
    payload: bytes = b""

    def encoded_size(self) -> int:
        return _SUBFRAME_HEADER.size + len(self.payload)


class ReplaySequenceWindow:
    """O(1) sliding-window replay filter for monotonically increasing sequence numbers."""

    __slots__ = ("_width", "_mask", "_highest", "_bitmap")

    def __init__(self, width: int = 512) -> None:
        if type(width) is not int or width < 1:
            raise ValueError("replay window width must be a positive integer")
        self._width = width
        self._mask = (1 << width) - 1
        self._highest = -1
        self._bitmap = 0

    @property
    def highest(self) -> int:
        return self._highest

    def accept(self, seq: int) -> bool:
        if type(seq) is not int or seq < 0 or seq >= (1 << 64):
            return False
        if self._highest < 0:
            self._highest = seq
            self._bitmap = 1
            return True
        if seq > self._highest:
            shift = seq - self._highest
            if shift >= self._width:
                self._bitmap = 1
            else:
                self._bitmap = ((self._bitmap << shift) | 1) & self._mask
            self._highest = seq
            return True
        delta = self._highest - seq
        if delta >= self._width:
            return False
        bit = 1 << delta
        if self._bitmap & bit:
            return False
        self._bitmap |= bit
        return True


def mlkem768_encapsulate(public_key_bytes: bytes) -> tuple[bytes, bytes]:
    """Encapsulate a 32-byte shared secret against a FIPS 203 ML-KEM-768 public key.

    Returns ``(shared_secret, ciphertext)`` and fails closed on invalid key length or encoding.
    """
    if not isinstance(public_key_bytes, (bytes, bytearray)) or len(public_key_bytes) != MLKEM768_PK_BYTES:
        raise ValueError("ML-KEM-768 public key must be exactly 1184 bytes")
    key = MLKEM768PublicKey.from_public_bytes(bytes(public_key_bytes))
    shared_secret, ciphertext = key.encapsulate()
    if len(shared_secret) != MLKEM768_SS_BYTES or len(ciphertext) != MLKEM768_CT_BYTES:
        raise ValueError("Unexpected ML-KEM-768 encapsulation output size")
    return shared_secret, ciphertext


def session_keys_pq(
    pq_shared: bytes,
    x25519_shared: bytes,
    host_session: str,
    phone_session: str,
    host_x25519_pk: bytes,
    phone_x25519_pk: bytes,
    pq_pk: bytes,
    pq_ct: bytes,
) -> tuple[bytes, bytes]:
    """Derive directional 32-byte PhoneLink session keys combining ML-KEM-768 and X25519."""
    if (
        len(pq_shared) != MLKEM768_SS_BYTES
        or len(x25519_shared) != X25519_KEY_BYTES
        or len(host_x25519_pk) != X25519_KEY_BYTES
        or len(phone_x25519_pk) != X25519_KEY_BYTES
        or len(pq_pk) != MLKEM768_PK_BYTES
        or len(pq_ct) != MLKEM768_CT_BYTES
    ):
        raise ValueError("Invalid hybrid post-quantum key derivation inputs")
    host_binding = bytes.fromhex(host_session)
    phone_binding = bytes.fromhex(phone_session)
    if len(host_binding) != 16 or len(phone_binding) != 16:
        raise ValueError("Invalid PhoneLink relay session binding")
    transcript = hashlib.sha256(
        PQ_KEY_DOMAIN + host_binding + phone_binding + host_x25519_pk + phone_x25519_pk + pq_pk + pq_ct
    ).digest()
    keys = HKDF(algorithm=hashes.SHA256(), length=64, salt=transcript, info=PQ_KEY_DOMAIN + b"session keys\n").derive(
        pq_shared + x25519_shared
    )
    return keys[:32], keys[32:]


def encode_subframes(frames: Sequence[MuxFrame]) -> bytes:
    out = bytearray()
    for frame in frames:
        if frame.type not in _VALID_FRAME_TYPES:
            raise ValueError(f"Unknown mux frame type: {frame.type}")
        if not 0 <= frame.stream_id <= 0xFFFFFFFF:
            raise ValueError("Mux stream_id out of range")
        out.extend(_SUBFRAME_HEADER.pack(frame.type, frame.stream_id, len(frame.payload)))
        out.extend(frame.payload)
    return bytes(out)


def decode_subframes(data: bytes) -> list[MuxFrame]:
    frames: list[MuxFrame] = []
    offset = 0
    total = len(data)
    while offset < total:
        if total - offset < _SUBFRAME_HEADER.size:
            raise ValueError("Truncated mux subframe header")
        frame_type, stream_id, length = _SUBFRAME_HEADER.unpack_from(data, offset)
        offset += _SUBFRAME_HEADER.size
        if frame_type not in _VALID_FRAME_TYPES:
            raise ValueError(f"Unsupported mux frame type: {frame_type}")
        if length > total - offset:
            raise ValueError("Truncated mux subframe payload")
        payload = data[offset : offset + length]
        offset += length
        frames.append(MuxFrame(frame_type, stream_id, payload))
    return frames


def encode_head_payload(meta: dict, body: bytes = b"") -> bytes:
    meta_bytes = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    return _U32.pack(len(meta_bytes)) + meta_bytes + body


def decode_head_payload(payload: bytes) -> tuple[dict, bytes]:
    if len(payload) < _U32.size:
        raise ValueError("Truncated mux header metadata length")
    (meta_len,) = _U32.unpack_from(payload, 0)
    if meta_len > len(payload) - _U32.size:
        raise ValueError("Truncated mux header metadata")
    raw_meta = payload[_U32.size : _U32.size + meta_len]
    meta = json.loads(raw_meta.decode("utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("Mux header metadata must be a JSON object")
    return meta, payload[_U32.size + meta_len :]


def encode_data_payload(data: bytes, *, end: bool) -> bytes:
    return (b"\x01" if end else b"\x00") + data


def decode_data_payload(payload: bytes) -> tuple[bytes, bool]:
    if len(payload) < 1:
        raise ValueError("Truncated mux data frame")
    flags = payload[0]
    if flags & ~0x01:
        raise ValueError("Unknown mux data flags")
    return payload[1:], bool(flags & 0x01)


def encode_window_update(credit: int) -> bytes:
    if type(credit) is not int or not 1 <= credit <= 0xFFFFFFFF:
        raise ValueError("Invalid flow-control credit")
    return _U32.pack(credit)


def decode_window_update(payload: bytes) -> int:
    if len(payload) != _U32.size:
        raise ValueError("Invalid window update length")
    (credit,) = _U32.unpack_from(payload, 0)
    if credit <= 0:
        raise ValueError("Window update credit must be positive")
    return credit


def encode_ws_msg_payload(kind: int, data: bytes, *, fin: bool = True) -> bytes:
    if kind not in (WS_MSG_TEXT, WS_MSG_BINARY):
        raise ValueError("Invalid WebSocket message kind")
    header = kind | (WS_MSG_FIN if fin else 0)
    return bytes((header,)) + data


def decode_ws_msg_payload(payload: bytes) -> tuple[int, bool, bytes]:
    if len(payload) < 1:
        raise ValueError("Truncated WebSocket message payload")
    header = payload[0]
    fin = bool(header & WS_MSG_FIN)
    kind = header & ~WS_MSG_FIN
    if kind not in (WS_MSG_TEXT, WS_MSG_BINARY):
        raise ValueError("Invalid WebSocket message kind")
    return kind, fin, payload[1:]


def encode_ws_close_payload(code: int, reason: str = "") -> bytes:
    safe_code = code if isinstance(code, int) and 1000 <= code <= 4999 else 1000
    reason_bytes = reason.encode("utf-8")[:123]
    return _U16.pack(safe_code) + reason_bytes


def decode_ws_close_payload(payload: bytes) -> tuple[int, str]:
    if len(payload) < _U16.size:
        return 1000, ""
    (code,) = _U16.unpack_from(payload, 0)
    reason = payload[_U16.size :].decode("utf-8", errors="replace")
    return code, reason


def seal_mux_packet(box: SecretBox, seq: int, frames: Sequence[MuxFrame], *, compress: bool = True) -> bytes:
    """Serialize, optionally gzip, and single-encrypt a batch of sub-frames as KMX1."""
    raw_batch = encode_subframes(frames)
    if len(raw_batch) > MUX_MAX_DECOMPRESSED_BYTES:
        raise ValueError("Mux batch exceeds maximum plaintext size")
    flags = 0
    body = raw_batch
    if compress and len(raw_batch) >= MUX_COMPRESSION_THRESHOLD:
        compressed = gzip.compress(raw_batch, compresslevel=6, mtime=0)
        if len(compressed) < len(raw_batch):
            flags |= MUX_FLAG_GZIP
            body = compressed
    plaintext = _SEQ_FLAGS.pack(seq, flags) + body
    nonce = secrets.token_bytes(SecretBox.NONCE_SIZE)
    return MUX_MAGIC + bytes(box.encrypt(plaintext, nonce))


def open_mux_packet(box: SecretBox, raw: bytes) -> tuple[int, list[MuxFrame]]:
    """Decrypt and decode a KMX1 packet with strict decompression-bomb enforcement."""
    min_size = len(MUX_MAGIC) + SecretBox.NONCE_SIZE + 16 + _SEQ_FLAGS.size
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < min_size or raw[:4] != MUX_MAGIC:
        raise ValueError("Invalid KMX1 packet header")
    plaintext = box.decrypt(bytes(raw[4:]))
    if len(plaintext) < _SEQ_FLAGS.size:
        raise ValueError("Truncated KMX1 plaintext")
    seq, flags = _SEQ_FLAGS.unpack_from(plaintext, 0)
    if flags & ~MUX_FLAG_GZIP:
        raise ValueError("Unsupported KMX1 flags")
    body = plaintext[_SEQ_FLAGS.size :]
    if flags & MUX_FLAG_GZIP:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                decoded = stream.read(MUX_MAX_DECOMPRESSED_BYTES + 1)
                if len(decoded) > MUX_MAX_DECOMPRESSED_BYTES or stream.read(1):
                    raise ValueError("Decompressed KMX1 batch exceeds size limit")
                body = decoded
        except (gzip.BadGzipFile, EOFError, OSError, zlib.error) as exc:
            raise ValueError("Invalid compressed KMX1 batch") from exc
    elif len(body) > MUX_MAX_DECOMPRESSED_BYTES:
        raise ValueError("KMX1 batch exceeds size limit")
    return seq, decode_subframes(body)


class MuxOutboundPump:
    """Priority-ordered, frame-coalescing, token-bucket-paced KMX1 sender."""

    def __init__(
        self,
        send_packet: Callable[[str], Awaitable[None]],
        outgoing: SecretBox,
        *,
        max_batch: int = MUX_MAX_BATCH_BYTES,
        burst: float = MUX_PACE_BURST,
        rate: float = MUX_PACE_RATE,
        compress: bool = True,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self._send_packet = send_packet
        self._outgoing = outgoing
        self._max_batch = max(4096, min(max_batch, MUX_MAX_BATCH_BYTES))
        self._burst = burst
        self._rate = rate
        self._compress = compress
        self._on_error = on_error
        self._queues: tuple[deque[MuxFrame], deque[MuxFrame], deque[MuxFrame]] = (
            deque(),
            deque(),
            deque(),
        )
        self._wake = asyncio.Event()
        self._queued_bytes = 0
        self._tokens = burst
        self._token_time = time.monotonic()
        self._seq = 0
        self._closed = False
        self._task: asyncio.Task[None] = asyncio.create_task(self._loop(), name="kollab-phone-mux-pump")

    def enqueue(self, frame: MuxFrame, priority: int = PRIORITY_NORMAL) -> None:
        if self._closed:
            return
        size = frame.encoded_size()
        if size > self._max_batch:
            raise ValueError(f"Mux subframe ({frame.encoded_size()} B) exceeds batch limit ({self._max_batch} B)")
        if self._queued_bytes + size > MUX_MAX_QUEUED_BYTES:
            raise BufferError("The phone outbound queue is full.")
        lane = max(PRIORITY_HIGH, min(PRIORITY_BULK, priority))
        self._queues[lane].append(frame)
        self._queued_bytes += size
        self._wake.set()

    def discard_stream(self, stream_id: int) -> None:
        for queue in self._queues:
            for _ in range(len(queue)):
                frame = queue.popleft()
                if frame.stream_id == stream_id:
                    self._queued_bytes -= frame.encoded_size()
                else:
                    queue.append(frame)

    def _has_queued(self) -> bool:
        return bool(self._queues[0] or self._queues[1] or self._queues[2])

    def _pop_batch(self) -> list[MuxFrame]:
        batch: list[MuxFrame] = []
        used = 0
        for queue in self._queues:
            while queue:
                size = queue[0].encoded_size()
                if batch and used + size > self._max_batch:
                    # Try higher-packed smaller frames from lower priorities? No:
                    # preserve strict priority ordering so control/WS never stalls behind bulk.
                    return batch
                batch.append(queue.popleft())
                used += size
                self._queued_bytes -= size
        return batch

    async def _acquire_token(self) -> None:
        while not self._closed:
            now = time.monotonic()
            self._tokens = min(
                self._burst,
                self._tokens + (now - self._token_time) * self._rate,
            )
            self._token_time = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            await asyncio.sleep((1.0 - self._tokens) / self._rate)

    async def _loop(self) -> None:
        try:
            while not self._closed:
                if not self._has_queued():
                    self._wake.clear()
                    if not self._has_queued():
                        await self._wake.wait()
                    if self._closed:
                        break
                    # Yield one event-loop turn so synchronous bursts (e.g. response
                    # headers + body + end, or multiple WS frames) coalesce into one packet.
                    await asyncio.sleep(0)
                if not self._has_queued() or self._closed:
                    continue
                await self._acquire_token()
                if self._closed or not self._has_queued():
                    continue
                batch = self._pop_batch()
                if not batch:
                    continue
                seq = self._seq
                self._seq += 1
                sealed = seal_mux_packet(self._outgoing, seq, batch, compress=self._compress)
                ciphertext = base64.b64encode(sealed).decode()
                await self._send_packet(ciphertext)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._closed = True
            for queue in self._queues:
                queue.clear()
            self._queued_bytes = 0
            if self._on_error is not None:
                self._on_error(exc)

    def close(self) -> None:
        self._closed = True
        self._wake.set()
        for queue in self._queues:
            queue.clear()
        self._queued_bytes = 0
        if not self._task.done():
            self._task.cancel()
