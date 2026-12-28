"""Tests for PhoneLink PQ hybrid handshake, KMX1 mux transport, Terminal WS tunnel, and host hardening.

Covers issues #2051, #2052, #2053, and #2058.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import secrets
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey
from fastapi import Request, WebSocket
from kollabor_engine import phone_link
from kollabor_engine.phone_mux import (
    FRAME_CALL_REQ,
    FRAME_CALL_RES,
    FRAME_DIAG,
    FRAME_HTTP_REQ,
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
    MUX_FLAG_GZIP,
    MUX_INITIAL_WINDOW,
    MUX_MAGIC,
    MUX_MAX_BATCH_BYTES,
    MUX_MAX_DECOMPRESSED_BYTES,
    PQ_KEM,
    PRIORITY_BULK,
    PRIORITY_HIGH,
    WS_MSG_TEXT,
    MuxFrame,
    MuxOutboundPump,
    ReplaySequenceWindow,
    decode_data_payload,
    decode_head_payload,
    decode_ws_close_payload,
    decode_ws_msg_payload,
    encode_head_payload,
    encode_window_update,
    encode_ws_close_payload,
    encode_ws_msg_payload,
    mlkem768_encapsulate,
    open_mux_packet,
    seal_mux_packet,
    session_keys_pq,
)
from nacl.bindings import crypto_scalarmult
from nacl.exceptions import CryptoError
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox

from plugins.hub.relay_state import RelayError
from tests.unit.test_phone_link import setup_link  # noqa: F401
from tests.unit.test_relay_contact_lookup import real_redis_url  # noqa: F401

FRONTEND = Path(__file__).resolve().parents[2] / "packages/kollabor-webui/frontend"


def _attach_mux_on_setup(setup_link_tuple):
    """Ensure the test fixture's host RelayClient routes KMX1 frames into PhoneLink."""
    manager, offer, host, phone, wire, *_ = setup_link_tuple
    identifier = offer["id"]
    host.set_raw_message_handler(
        lambda peer, peer_session, host_session, raw: manager._receive_mux(
            identifier, peer, peer_session, host_session, raw
        )
    )
    return manager, offer, host, phone, wire


async def _handshake_pq_mux(setup_link_tuple):
    """Complete an authenticated X25519 + ML-KEM-768 + mux phone_session handshake."""
    manager, offer, host, phone, wire = _attach_mux_on_setup(setup_link_tuple)
    if not manager.records[offer["id"]]["key"]:
        await manager.approve(offer["id"], phone.public_key)
    phone_x25519 = PrivateKey.generate()
    pq_private = MLKEM768PrivateKey.generate()
    pq_public_bytes = pq_private.public_key().public_bytes_raw()
    reply = await phone.request(
        host.public_key,
        "phone_session",
        {
            "public_key": phone_x25519.public_key.encode().hex(),
            "pq_kem": PQ_KEM,
            "pq_public_key": base64.b64encode(pq_public_bytes).decode(),
            "mux": True,
            "mux_max_batch": MUX_MAX_BATCH_BYTES,
            "frame_compression": True,
            "max_chunk": 24 * 1024,
            "coalesce_reads": True,
            "zero_body_autorun": True,
            "one_message": True,
        },
    )
    assert reply["pq_kem"] == PQ_KEM
    assert reply["mux"] is True
    pq_ct = base64.b64decode(reply["pq_ciphertext"], validate=True)
    assert len(pq_ct) == MLKEM768_CT_BYTES
    pq_shared = pq_private.decapsulate(pq_ct)
    host_x25519_bytes = bytes.fromhex(reply["public_key"])
    x25519_shared = crypto_scalarmult(bytes(phone_x25519), host_x25519_bytes)
    phone_to_host, host_to_phone = session_keys_pq(
        pq_shared,
        x25519_shared,
        host.status()["session"],
        phone.status()["session"],
        host_x25519_bytes,
        phone_x25519.public_key.encode(),
        pq_public_bytes,
        pq_ct,
    )
    phone_out = SecretBox(phone_to_host)
    phone_in = SecretBox(host_to_phone)

    incoming_frames: asyncio.Queue[MuxFrame] = asyncio.Queue()
    recv_window = ReplaySequenceWindow()

    def on_phone_raw(peer, peer_session, local_session, raw):
        seq, frames = open_mux_packet(phone_in, raw)
        assert recv_window.accept(seq)
        for frame in frames:
            incoming_frames.put_nowait(frame)

    phone.set_raw_message_handler(on_phone_raw)
    seq_box = {"seq": 0}

    async def send_mux(*frames: MuxFrame):
        sealed = seal_mux_packet(phone_out, seq_box["seq"], list(frames))
        seq_box["seq"] += 1
        b64 = base64.b64encode(sealed).decode()
        # Keep every KMX1 packet compact even though cross-worker routes allow more.
        assert len(b64) < 48 * 1024
        await phone.send_raw_ciphertext(host.public_key, b64)

    async def recv_until(predicate, timeout: float = 5.0) -> list[MuxFrame]:
        collected: list[MuxFrame] = []
        async with asyncio.timeout(timeout):
            while True:
                frame = await incoming_frames.get()
                collected.append(frame)
                if predicate(collected):
                    return collected

    return {
        "manager": manager,
        "offer": offer,
        "host": host,
        "phone": phone,
        "wire": wire,
        "reply": reply,
        "phone_out": phone_out,
        "phone_in": phone_in,
        "send_mux": send_mux,
        "incoming": incoming_frames,
        "recv_until": recv_until,
    }


def test_replay_sequence_window_o1_out_of_order_and_bounds():
    win = ReplaySequenceWindow(width=512)
    assert win.accept(0) is True
    assert win.accept(0) is False
    assert win.accept(5) is True
    assert win.accept(3) is True
    assert win.accept(3) is False
    assert win.accept(1) is True
    assert win.accept(512) is True
    # 0 is now 512 behind highest (512), so outside [highest - 511, highest].
    assert win.accept(0) is False
    assert win.accept(2) is True
    assert win.accept(-1) is False
    assert win.accept(True) is False  # bool is not accepted as int


def test_kmx1_seal_open_compression_and_bomb_guard():
    key = secrets.token_bytes(32)
    box = SecretBox(key)
    # Small frame stays uncompressed; larger repetitive frame gzips.
    small = MuxFrame(FRAME_PING, 0, b"12345678")
    sealed_small = seal_mux_packet(box, 0, [small])
    assert sealed_small.startswith(MUX_MAGIC)
    seq, decoded_small = open_mux_packet(box, sealed_small)
    assert seq == 0 and decoded_small == [small]

    big_payload = b"A" * 4096
    big = MuxFrame(FRAME_HTTP_RES_DATA, 7, b"\x01" + big_payload)
    sealed_big = seal_mux_packet(box, 42, [big])
    assert len(sealed_big) < 300  # gzipped tightly
    seq2, decoded_big = open_mux_packet(box, sealed_big)
    assert seq2 == 42 and decoded_big == [big]

    # Tampered MAC fails closed.
    corrupted = bytearray(sealed_small)
    corrupted[-1] ^= 0xFF
    with pytest.raises(CryptoError):
        open_mux_packet(box, bytes(corrupted))

    # Gzip decompression bomb (> 256 KiB) fails closed.
    bomb_gz = gzip.compress(b"Z" * (MUX_MAX_DECOMPRESSED_BYTES + 1024), mtime=0)
    bomb_plaintext = (7).to_bytes(8, "big") + bytes((MUX_FLAG_GZIP,)) + bomb_gz
    bomb_packet = MUX_MAGIC + bytes(box.encrypt(bomb_plaintext, secrets.token_bytes(24)))
    with pytest.raises(ValueError, match="size limit"):
        open_mux_packet(box, bomb_packet)


@pytest.mark.asyncio
async def test_mux_outbound_pump_prioritizes_high_over_bulk_and_coalesces():
    key = secrets.token_bytes(32)
    box = SecretBox(key)
    sent_batches: list[list[MuxFrame]] = []

    async def capture(b64: str) -> None:
        assert len(b64) < 48 * 1024
        raw = base64.b64decode(b64, validate=True)
        _seq, frames = open_mux_packet(box, raw)
        sent_batches.append(frames)

    pump = MuxOutboundPump(capture, box, max_batch=MUX_MAX_BATCH_BYTES)
    try:
        # Enqueue two large BULK frames (each 20 KiB -> cannot fit together in 34 KiB)
        # followed by a HIGH priority PING in the same tick.
        bulk1 = MuxFrame(FRAME_HTTP_RES_DATA, 1, b"\x00" + b"b" * (20 * 1024))
        bulk2 = MuxFrame(FRAME_HTTP_RES_DATA, 1, b"\x01" + b"c" * (20 * 1024))
        ping = MuxFrame(FRAME_PING, 0, b"wakeping")
        pump.enqueue(bulk1, PRIORITY_BULK)
        pump.enqueue(bulk2, PRIORITY_BULK)
        pump.enqueue(ping, PRIORITY_HIGH)

        async with asyncio.timeout(2.0):
            while sum(len(b) for b in sent_batches) < 3:
                await asyncio.sleep(0.01)

        # HIGH priority PING must be first in batch 0, coalesced with bulk1; bulk2 follows in batch 1.
        assert sent_batches[0][0] == ping
        assert sent_batches[0][1] == bulk1
        assert sent_batches[1] == [bulk2]
    finally:
        pump.close()


@pytest.mark.asyncio
async def test_pq_handshake_rejects_malformed_keys_and_forged_kmx1_does_not_drop_session(setup_link):  # noqa: F811
    manager, offer, host, phone, wire = _attach_mux_on_setup(setup_link)
    await manager.approve(offer["id"], phone.public_key)
    phone_x25519 = PrivateKey.generate()

    # Wrong PQ KEM name fails closed.
    with pytest.raises(RelayError):
        await phone.request(
            host.public_key,
            "phone_session",
            {
                "public_key": phone_x25519.public_key.encode().hex(),
                "pq_kem": "ml-kem-512",
                "pq_public_key": base64.b64encode(b"x" * 1184).decode(),
            },
        )

    # Wrong key length fails closed.
    with pytest.raises(RelayError):
        await phone.request(
            host.public_key,
            "phone_session",
            {
                "public_key": phone_x25519.public_key.encode().hex(),
                "pq_kem": PQ_KEM,
                "pq_public_key": base64.b64encode(b"short").decode(),
            },
        )

    # Valid PQ+mux handshake succeeds; forged KMX1 packet is dropped silently without closing session.
    ctx = await _handshake_pq_mux(setup_link)
    forged = MUX_MAGIC + secrets.token_bytes(64)
    await phone.send_raw_ciphertext(host.public_key, base64.b64encode(forged).decode())
    await asyncio.sleep(0.05)

    # Session is still alive and answers PING with PONG.
    token = secrets.token_bytes(8)
    await ctx["send_mux"](MuxFrame(FRAME_PING, 0, token))
    frames = await ctx["recv_until"](lambda fs: any(f.type == FRAME_PONG for f in fs))
    pong = next(f for f in frames if f.type == FRAME_PONG)
    assert pong.payload == token


@pytest.mark.asyncio
async def test_mux_http_inline_large_flow_control_sse_and_reset(setup_link):  # noqa: F811
    manager, offer, host, phone, wire, *_ = setup_link
    sse_cancelled = asyncio.Event()
    large_body = secrets.token_bytes(320 * 1024)  # > 256 KiB initial window!

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        path = scope["path"]
        req = await receive()
        if path == "/sessions/echo":
            payload = json.dumps({"method": scope["method"], "len": len(req["body"])}).encode()
            await send(
                {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]}
            )
            await send({"type": "http.response.body", "body": payload, "more_body": False})
            return
        if path == "/sessions/large":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/octet-stream")],
                }
            )
            await send({"type": "http.response.body", "body": large_body, "more_body": False})
            return
        if path == "/sessions/stream":
            await send(
                {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]}
            )
            await send({"type": "http.response.body", "body": b"data: hello\n\n", "more_body": True})
            try:
                await receive()  # parks until cancelled by STREAM_RESET
            except asyncio.CancelledError:
                sse_cancelled.set()
                raise

    manager.app = app
    ctx = await _handshake_pq_mux(setup_link)

    # 1. Small POST -> single inline HTTP_RES_HEAD frame with e=True (1 RTT!).
    await ctx["send_mux"](
        MuxFrame(
            FRAME_HTTP_REQ,
            1,
            encode_head_payload(
                {"m": "POST", "p": "/sessions/echo", "h": [["content-type", "text/plain"]], "s": 5, "e": True},
                b"hello",
            ),
        )
    )
    frames = await ctx["recv_until"](lambda fs: any(f.stream_id == 1 for f in fs))
    res1 = next(f for f in frames if f.stream_id == 1)
    assert res1.type == FRAME_HTTP_RES_HEAD
    meta1, body1 = decode_head_payload(res1.payload)
    assert meta1["st"] == 200 and meta1["e"] is True
    assert json.loads(body1) == {"method": "POST", "len": 5}

    # 2. Large response (> 256 KiB initial window) pauses at window and completes after WINDOW_UPDATE!
    await ctx["send_mux"](
        MuxFrame(
            FRAME_HTTP_REQ,
            2,
            encode_head_payload({"m": "GET", "p": "/sessions/large", "h": [], "s": 0, "e": True}),
        )
    )
    received = bytearray()
    saw_end = False
    window_sent = False
    async with asyncio.timeout(5.0):
        while not saw_end:
            frame = await ctx["incoming"].get()
            if frame.stream_id != 2:
                continue
            if frame.type == FRAME_HTTP_RES_HEAD:
                meta2, body2 = decode_head_payload(frame.payload)
                assert meta2["st"] == 200
                received.extend(body2)
                saw_end = meta2.get("e") is True
            elif frame.type == FRAME_HTTP_RES_DATA:
                chunk, end = decode_data_payload(frame.payload)
                received.extend(chunk)
                saw_end = end
                if not window_sent and len(received) >= 128 * 1024:
                    window_sent = True
                    await ctx["send_mux"](MuxFrame(FRAME_WINDOW_UPDATE, 2, encode_window_update(MUX_INITIAL_WINDOW)))
    assert bytes(received) == large_body
    assert window_sent is True

    # 3. SSE stream pushes immediately and cancels cleanly on STREAM_RESET.
    await ctx["send_mux"](
        MuxFrame(
            FRAME_HTTP_REQ,
            3,
            encode_head_payload({"m": "GET", "p": "/sessions/stream", "h": [], "s": 0, "e": True}),
        )
    )
    sse_frames = await ctx["recv_until"](lambda fs: any(f.stream_id == 3 and f.type == FRAME_HTTP_RES_DATA for f in fs))
    sse_data = next(f for f in sse_frames if f.stream_id == 3 and f.type == FRAME_HTTP_RES_DATA)
    chunk, ended = decode_data_payload(sse_data.payload)
    assert chunk == b"data: hello\n\n" and ended is False

    await ctx["send_mux"](MuxFrame(FRAME_STREAM_RESET, 3, b"{}"))
    await asyncio.wait_for(sse_cancelled.wait(), timeout=2.0)

    # 4. Disallowed HTTP route resets cleanly.
    await ctx["send_mux"](
        MuxFrame(
            FRAME_HTTP_REQ,
            4,
            encode_head_payload({"m": "GET", "p": "/phonelink/phones", "h": [], "s": 0, "e": True}),
        )
    )
    reset_frames = await ctx["recv_until"](lambda fs: any(f.stream_id == 4 for f in fs))
    assert next(f for f in reset_frames if f.stream_id == 4).type == FRAME_STREAM_RESET


@pytest.mark.asyncio
async def test_mux_terminal_ws_tunnel_injects_auth_fragments_and_confines_paths(setup_link, monkeypatch):  # noqa: F811
    manager, offer, host, phone, wire, *_ = setup_link
    secret_host_token = "host-loopback-secret-token-xyz"
    monkeypatch.setattr(phone_link, "get_token", lambda: secret_host_token)

    observed_messages: list[str] = []
    disconnected = asyncio.Event()
    huge_output = "X" * (45 * 1024)  # > 32 KiB -> exercises WS_MSG fragmentation

    async def ws_app(scope, receive, send):
        assert scope["type"] == "websocket"
        assert scope["path"] == "/sessions/s1/code/terminal"
        connect = await receive()
        assert connect["type"] == "websocket.connect"
        await send({"type": "websocket.accept"})
        # First message MUST be the host-injected loopback auth token.
        auth_msg = await receive()
        assert auth_msg["type"] == "websocket.receive"
        auth = json.loads(auth_msg["text"])
        assert auth == {"type": "auth", "token": secret_host_token}
        while True:
            msg = await receive()
            if msg["type"] == "websocket.disconnect":
                disconnected.set()
                return
            observed_messages.append(msg["text"])
            parsed = json.loads(msg["text"])
            if parsed["type"] == "open":
                await send({"type": "websocket.send", "text": json.dumps({"type": "ready", "sessionId": "term-1"})})
                await send(
                    {"type": "websocket.send", "text": json.dumps({"type": "output", "data": huge_output, "seq": 0})}
                )

    manager.app = ws_app
    ctx = await _handshake_pq_mux(setup_link)

    # Disallowed WS paths are rejected with 1008 without ever invoking ASGI.
    for bad_path in (
        "/phonelink",
        "/sessions/../admin/code/terminal",
        "/sessions/s1/code/terminal?token=leak",
        "/sessions/s1/voice",
    ):
        sid = 50 + hash(bad_path) % 1000
        await ctx["send_mux"](MuxFrame(FRAME_WS_OPEN, sid, json.dumps({"p": bad_path}).encode()))
        closed = await ctx["recv_until"](lambda fs, s=sid: any(f.stream_id == s for f in fs))
        close_frame = next(f for f in closed if f.stream_id == sid)
        assert close_frame.type == FRAME_WS_CLOSE
        code, _ = decode_ws_close_payload(close_frame.payload)
        assert code == 1008

    # Allowed Terminal WS opens, strips phone's empty auth, and reassembles >32 KiB output!
    await ctx["send_mux"](MuxFrame(FRAME_WS_OPEN, 10, json.dumps({"p": "/sessions/s1/code/terminal"}).encode()))
    opened = await ctx["recv_until"](lambda fs: any(f.stream_id == 10 and f.type == FRAME_WS_OPENED for f in fs))
    assert any(f.type == FRAME_WS_OPENED for f in opened)

    # Phone sends empty auth + open (coalesced in one packet!), token never leaves host.
    await ctx["send_mux"](
        MuxFrame(
            FRAME_WS_MSG, 10, encode_ws_msg_payload(WS_MSG_TEXT, json.dumps({"type": "auth", "token": ""}).encode())
        ),
        MuxFrame(
            FRAME_WS_MSG,
            10,
            encode_ws_msg_payload(WS_MSG_TEXT, json.dumps({"type": "open", "cols": 80, "rows": 24}).encode()),
        ),
    )

    ws_messages: list[str] = []
    frag = bytearray()
    async with asyncio.timeout(5.0):
        while len(ws_messages) < 2:
            frame = await ctx["incoming"].get()
            if frame.stream_id != 10 or frame.type != FRAME_WS_MSG:
                continue
            kind, fin, chunk = decode_ws_msg_payload(frame.payload)
            assert kind == WS_MSG_TEXT
            frag.extend(chunk)
            if fin:
                text = frag.decode("utf-8")
                assert secret_host_token not in text
                ws_messages.append(text)
                frag.clear()

    assert json.loads(ws_messages[0]) == {"type": "ready", "sessionId": "term-1"}
    assert json.loads(ws_messages[1]) == {"type": "output", "data": huge_output, "seq": 0}
    # Host stripped the phone's empty auth message before forwarding to ws_app.
    assert [json.loads(m)["type"] for m in observed_messages] == ["open"]

    # Closing from phone triggers websocket.disconnect on host ASGI task.
    await ctx["send_mux"](MuxFrame(FRAME_WS_CLOSE, 10, encode_ws_close_payload(1000, "bye")))
    await asyncio.wait_for(disconnected.wait(), timeout=2.0)


@pytest.mark.asyncio
async def test_encrypted_diag_call_static_cache_and_directory_ready_cache(setup_link, tmp_path, monkeypatch):  # noqa: F811
    manager, offer, host, phone, wire, *_ = setup_link
    ctx = await _handshake_pq_mux(setup_link)

    # 1. Encrypted FRAME_DIAG accepts relay_host_session_changed (#2058).
    await ctx["send_mux"](MuxFrame(FRAME_DIAG, 0, json.dumps({"event": "relay_host_session_changed"}).encode()))
    async with asyncio.timeout(2.0):
        while not any(
            e.get("event") == "phone_diagnostic" and e.get("phone_event") == "relay_host_session_changed"
            for e in manager.event_log.snapshot()
        ):
            await asyncio.sleep(0.01)

    # 2. High-priority CALL_REQ returns CALL_RES over mux.
    await ctx["send_mux"](
        MuxFrame(
            FRAME_CALL_REQ,
            20,
            json.dumps(
                {
                    "op": "call_open",
                    "id": "c" * 32,
                    "voice_session_id": "11111111-1111-4111-8111-111111111111",
                    "generation": 1,
                }
            ).encode(),
        )
    )
    call_frames = await ctx["recv_until"](lambda fs: any(f.stream_id == 20 and f.type == FRAME_CALL_RES for f in fs))
    call_res = json.loads(next(f for f in call_frames if f.stream_id == 20).payload)
    assert call_res == {"error": "call_unavailable"}

    # 3. Static phone-app bundle caching avoids redundant disk reads and invalidates on change (#2058).
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    js_file = app_dir / "phone-app.js.gz"
    css_file = app_dir / "phone-app.css.gz"
    js_file.write_bytes(b"\x1f\x8binitial-bundle")
    css_file.write_bytes(b"\x1f\x8binitial-css")
    monkeypatch.setattr(phone_link, "app_directory", lambda: app_dir)

    read_calls = 0
    real_read_bytes = Path.read_bytes

    def counting_read_bytes(self: Path) -> bytes:
        nonlocal read_calls
        if self.parent == app_dir:
            read_calls += 1
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", counting_read_bytes)
    _, data1 = manager._phone_app(offer["id"], "/phone-app/phone-app.js.gz")
    _, data2 = manager._phone_app(offer["id"], "/phone-app/phone-app.js.gz")
    assert data1 == data2 == b"\x1f\x8binitial-bundle"
    assert read_calls == 1

    _, m1 = manager._phone_app(offer["id"], "/phone-app/manifest.json")
    reads_after_first_manifest = read_calls
    _, m2 = manager._phone_app(offer["id"], "/phone-app/manifest.json")
    assert m1 == m2
    assert read_calls == reads_after_first_manifest

    (app_dir / "phone-app.css").write_bytes(b"body { color: red }")
    (app_dir / "phone-app.css.gz").write_bytes(gzip.compress(b"body { color: red }"))
    for gzip_css, expected in [(False, "phone-app.css"), (True, "phone-app.css.gz")]:
        _, payload = manager._phone_app(offer["id"], "/phone-app/manifest.json", gzip_css=gzip_css)
        names = {item["name"] for item in json.loads(payload)["files"]}
        assert names == {expected, "phone-app.js.gz"}

    # Updating the file size invalidates both static and manifest caches automatically.
    js_file.write_bytes(b"\x1f\x8bupdated-bundle-longer")
    _, data3 = manager._phone_app(offer["id"], "/phone-app/phone-app.js.gz")
    assert data3 == b"\x1f\x8bupdated-bundle-longer"

    # 4. directory_ready caches negative control-endpoint mismatches (#2058).
    discover_calls = 0

    async def fake_discover(origin: str):
        nonlocal discover_calls
        discover_calls += 1
        return SimpleNamespace(manifest={"endpoints": {"control": "https://other.example/relay/v1"}})

    class NoopStore:
        def __init__(self, _path):
            pass

        def accept(self, _result):
            pass

    monkeypatch.setattr(phone_link, "discover", fake_discover)
    monkeypatch.setattr(phone_link, "DiscoveryStore", NoopStore)
    # Restore real unbound method (fixture replaced manager.directory_ready on instance).
    manager.__dict__.pop("directory_ready", None)
    assert await manager.directory_ready("https://relay.example") is False
    assert await manager.directory_ready("https://relay.example") is False
    assert discover_calls == 1


@pytest.mark.asyncio
async def test_legacy_phone_http_accepts_out_of_order_packets_within_sliding_window(setup_link):  # noqa: F811
    """Out-of-order concurrent legacy phone_http packets succeed while replays fail (#2058)."""
    manager, offer, host, phone, *_ = setup_link
    await manager.approve(offer["id"], phone.public_key)
    ephemeral = PrivateKey.generate()
    reply = await phone.request(host.public_key, "phone_session", {"public_key": ephemeral.public_key.encode().hex()})
    shared = Box(ephemeral, PublicKey(bytes.fromhex(reply["public_key"]))).shared_key()
    phone_to_host, host_to_phone = phone_link.session_keys(shared, host.status()["session"], phone.status()["session"])
    out_box = SecretBox(phone_to_host)
    in_box = SecretBox(host_to_phone)

    async def send_seq(seq: int):
        raw = json.dumps({"op": "cancel", "id": secrets.token_hex(16), "seq": seq}).encode()
        res = await phone.request(
            host.public_key,
            "phone_http",
            {"packet": base64.b64encode(out_box.encrypt(raw)).decode()},
        )
        return json.loads(in_box.decrypt(base64.b64decode(res["packet"])))

    # Send seq 2 first, then out-of-order seq 0 and seq 1 -> all succeed!
    assert (await send_seq(2))["ok"] is True
    assert (await send_seq(0))["ok"] is True
    assert (await send_seq(1))["ok"] is True
    # Replaying seq 1 must fail closed.
    with pytest.raises(RelayError):
        await send_seq(1)


@pytest.mark.skipif(not shutil.which("node") or not (FRONTEND / "node_modules").exists(), reason="needs node + npm ci")
def test_python_and_js_fips203_pq_kdf_and_kmx1_packet_interop(tmp_path):
    """Real cross-language interop between phone_mux.py and phone-mux.ts."""
    host_x25519 = PrivateKey.generate()
    phone_x25519 = PrivateKey.generate()
    host_session = secrets.token_hex(16)
    phone_session = secrets.token_hex(16)

    # Step 1: JS generates ML-KEM-768 keypair.
    gen_script = tmp_path / "gen.mts"
    gen_script.write_text(
        f"import {{ mlkem768Keygen }} from '{FRONTEND}/src/phonelink/phone-mux.ts';\n"
        "const { publicKey, secretKey } = mlkem768Keygen();\n"
        "console.log(JSON.stringify({\n"
        "  pk: Buffer.from(publicKey).toString('base64'),\n"
        "  sk: Buffer.from(secretKey).toString('base64'),\n"
        "}));\n"
    )
    gen_out = subprocess.run(["node", str(gen_script)], cwd=FRONTEND, capture_output=True, text=True, check=True)
    js_keys = json.loads(gen_out.stdout)
    pq_pk = base64.b64decode(js_keys["pk"])

    # Step 2: Python encapsulates + derives hybrid keys + seals a compressed KMX1 packet.
    pq_shared, pq_ct = mlkem768_encapsulate(pq_pk)
    x25519_shared = crypto_scalarmult(bytes(host_x25519), bytes(phone_x25519.public_key))
    py_p2h, py_h2p = session_keys_pq(
        pq_shared,
        x25519_shared,
        host_session,
        phone_session,
        host_x25519.public_key.encode(),
        phone_x25519.public_key.encode(),
        pq_pk,
        pq_ct,
    )
    host_frame = MuxFrame(
        FRAME_HTTP_RES_HEAD,
        9,
        encode_head_payload(
            {"st": 200, "h": [["content-type", "application/json"]], "e": True}, b'{"hello":"quantum"}' * 30
        ),
    )
    py_kmx = seal_mux_packet(SecretBox(py_h2p), 7, [host_frame])

    # Step 3: JS decapsulates, derives hybrid keys, opens Python's KMX1 packet, and seals a reply back.
    verify_script = tmp_path / "verify.mts"
    verify_script.write_text(
        "import { muxCryptoReady, mlkem768Decapsulate, sessionKeysPQ, openMuxPacket, sealMuxPacket, FRAME_PING } "
        f"from '{FRONTEND}/src/phonelink/phone-mux.ts';\n"
        "await muxCryptoReady();\n"
        "const input = JSON.parse(process.argv[2]);\n"
        "const pqSk = new Uint8Array(Buffer.from(input.pqSk, 'base64'));\n"
        "const pqPk = new Uint8Array(Buffer.from(input.pqPk, 'base64'));\n"
        "const pqCt = new Uint8Array(Buffer.from(input.pqCt, 'base64'));\n"
        "const pqShared = mlkem768Decapsulate(pqCt, pqSk);\n"
        "const xShared = new Uint8Array(Buffer.from(input.xShared, 'hex'));\n"
        "const hostPk = new Uint8Array(Buffer.from(input.hostPk, 'hex'));\n"
        "const phonePk = new Uint8Array(Buffer.from(input.phonePk, 'hex'));\n"
        "const { outgoing, incoming } = await sessionKeysPQ(\n"
        "  pqShared, xShared, input.hostSession, input.phoneSession, hostPk, phonePk, pqPk, pqCt);\n"
        "const opened = await openMuxPacket(incoming, new Uint8Array(Buffer.from(input.pyKmx, 'base64')));\n"
        "const reply = await sealMuxPacket(outgoing, 11, [\n"
        "  { type: FRAME_PING, streamId: 0, payload: new TextEncoder().encode('js2py123') }]);\n"
        "console.log(JSON.stringify({\n"
        "  outgoing: Buffer.from(outgoing).toString('hex'),\n"
        "  incoming: Buffer.from(incoming).toString('hex'),\n"
        "  seq: opened.seq,\n"
        "  streamId: opened.frames[0].streamId,\n"
        "  replyB64: Buffer.from(reply).toString('base64'),\n"
        "}));\n"
    )
    payload = json.dumps(
        {
            "pqSk": js_keys["sk"],
            "pqPk": js_keys["pk"],
            "pqCt": base64.b64encode(pq_ct).decode(),
            "xShared": x25519_shared.hex(),
            "hostPk": host_x25519.public_key.encode().hex(),
            "phonePk": phone_x25519.public_key.encode().hex(),
            "hostSession": host_session,
            "phoneSession": phone_session,
            "pyKmx": base64.b64encode(py_kmx).decode(),
        }
    )
    ver_out = subprocess.run(
        ["node", str(verify_script), payload], cwd=FRONTEND, capture_output=True, text=True, check=True
    )
    js_res = json.loads(ver_out.stdout)

    # Exact bit-for-bit key equality + bidirectional KMX1 decryption!
    assert js_res["outgoing"] == py_p2h.hex()
    assert js_res["incoming"] == py_h2p.hex()
    assert js_res["seq"] == 7
    assert js_res["streamId"] == 9

    py_seq, py_frames = open_mux_packet(SecretBox(py_p2h), base64.b64decode(js_res["replyB64"]))
    assert py_seq == 11
    assert py_frames == [MuxFrame(FRAME_PING, 0, b"js2py123")]


@pytest.mark.skipif(not shutil.which("node") or not (FRONTEND / "node_modules").exists(), reason="needs node + npm ci")
@pytest.mark.parametrize("two_workers", [False, True], ids=["single-worker", "redis-two-workers"])
@pytest.mark.asyncio
async def test_live_js_phone_transport_pq_mux_multi_terminal_ws_and_sse_over_real_relay(
    tmp_path, monkeypatch, request, two_workers
):
    """Live end-to-end proof: real JS PhoneTransport <-> real RelayService <-> real PhoneLink.

    Verifies ML-KEM-768 + X25519 negotiation, phone_mux HTTP + 2 open SSE streams +
    3 simultaneous tunneled Terminal WebSockets + wake() PING/PONG without stalling.
    """
    import time

    import aiohttp
    from aiohttp.test_utils import TestServer
    from fastapi import FastAPI, WebSocketDisconnect
    from fastapi.responses import Response, StreamingResponse

    from plugins.hub import relay_service
    from plugins.hub.relay_client import RelayClient

    origin = "https://relay.example"
    secret_token = "live-loopback-secret-token"
    monkeypatch.setattr(phone_link, "get_token", lambda: secret_token)

    app = FastAPI()
    bundle = secrets.token_bytes(MUX_INITIAL_WINDOW + 48 * 1024)

    @app.get("/sessions/large-result")
    async def large_result():
        return Response(bundle, media_type="application/octet-stream")

    @app.get("/sessions")
    async def list_sessions(request: Request):
        return {"ok": True, "authed": request.headers.get("authorization") == f"Bearer {secret_token}"}

    @app.get("/sessions/{sid}/events")
    async def session_events(sid: str):
        async def stream():
            yield f'data: {{"sid":"{sid}"}}\n\n'.encode()
            await asyncio.Future()

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.websocket("/sessions/{sid}/code/terminal")
    async def terminal_ws(ws: WebSocket, sid: str):
        await ws.accept()
        auth = json.loads(await ws.receive_text())
        if auth != {"type": "auth", "token": secret_token}:
            await ws.close(code=4401)
            return
        try:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "open":
                    await ws.send_json({"type": "ready", "sessionId": f"shell-{sid}"})
                elif msg.get("type") == "input":
                    await ws.send_json({"type": "output", "data": f"echo:{msg['data']}", "seq": 0})
        except WebSocketDisconnect:
            return

    manager = phone_link.PhoneLink(app, tmp_path / "phones")
    await manager.start()
    identifier = secrets.token_hex(16)
    host = RelayClient(tmp_path, state_dir=tmp_path / "host")
    host.set_request_handler(lambda peer, method, payload: manager._receive(identifier, peer, method, payload))
    host.add_peer_session_listener(lambda _: manager._invalidate(identifier))
    manager.records[identifier] = {
        "origin": origin,
        "name": "Live Phone",
        "key": "",
        "host": host.public_key,
        "seen": 0,
        "created": int(time.time()),
        "expires": int(time.time()) + 300,
    }
    manager.clients[identifier] = host

    async def fake_network():
        return {"origin": origin, "network": "test", "device": "test"}

    async def fake_ready(_):
        return True

    manager.network = fake_network
    manager.directory_ready = fake_ready

    backend_url = request.getfixturevalue("real_redis_url") if two_workers else None
    relay = TestServer(
        relay_service.create_app(
            relay_service.RelayConfig(
                origin,
                "d" * 32,
                backend_url=backend_url,
                dev_in_memory=not two_workers,
            )
        )
    )
    phone_relay = (
        TestServer(
            relay_service.create_app(
                relay_service.RelayConfig(
                    origin,
                    "e" * 32,
                    backend_url=backend_url,
                )
            )
        )
        if two_workers
        else relay
    )
    await relay.start_server()
    await phone_relay.start_server()
    script = tmp_path / "live_pq_mux.mts"
    script.write_text(
        "import assert from 'node:assert/strict';\n"
        "import { createHash } from 'node:crypto';\n"
        f"import {{ PhoneTransport }} from '{FRONTEND}/src/phonelink/phone-transport.ts';\n"
        "const settings = JSON.parse(process.argv[2]);\n"
        "const NativeSocket = globalThis.WebSocket;\n"
        "globalThis.WebSocket = class extends NativeSocket {\n"
        "  constructor(_url: string | URL, protocol?: string | string[]) { super(settings.socket, protocol); }\n"
        "} as typeof WebSocket;\n"
        "Object.assign(globalThis, {\n"
        "  window: globalThis,\n"
        "  location: new URL('https://relay.example/relay/v1/phone/'),\n"
        "  localStorage: { setItem: () => {}, getItem: () => null },\n"
        "  sessionStorage: { removeItem: () => {} },\n"
        "});\n"
        "const transport = new PhoneTransport(settings.identity, (state) => console.error('STATE:', state));\n"
        "try {\n"
        "  await transport.connect();\n"
        "  console.error('S1:connected', transport.negotiatedPqKem, transport.muxEnabled);\n"
        "  assert.equal(transport.negotiatedPqKem, 'ml-kem-768');\n"
        "  assert.equal(transport.muxEnabled, true);\n"
        "  const uninstall = transport.installFetch();\n"
        "  // Hold 2 SSE streams open concurrently.\n"
        "  const [sse1, sse2] = await Promise.all([\n"
        "    fetch('/engine/sessions/a/events'), fetch('/engine/sessions/b/events')]);\n"
        "  console.error('S2:sse_headers');\n"
        "  const [r1, r2] = [sse1.body!.getReader(), sse2.body!.getReader()];\n"
        '  assert.match(new TextDecoder().decode((await r1.read()).value), /"sid":"a"/);\n'
        '  assert.match(new TextDecoder().decode((await r2.read()).value), /"sid":"b"/);\n'
        "  console.error('S3:sse_data');\n"
        "  // Open 3 simultaneous tunneled Terminal WebSockets while SSE streams remain open!\n"
        "  const openTab = (sid: string) => new Promise<string>((resolve, reject) => {\n"
        "    const ws = new WebSocket(`wss://relay.example/engine/sessions/${sid}/code/terminal`);\n"
        "    ws.onerror = () => reject(new Error('ws error'));\n"
        "    ws.onclose = (ev) => reject(new Error(`Terminal ${sid} closed before output (${ev.code})`));\n"
        "    ws.onopen = () => {\n"
        "      console.error('S4:ws_open', sid);\n"
        "      ws.send(JSON.stringify({ type: 'auth', token: '' }));\n"
        "      ws.send(JSON.stringify({ type: 'open', cols: 80, rows: 24 }));\n"
        "      ws.send(JSON.stringify({ type: 'input', data: sid }));\n"
        "    };\n"
        "    let gotReady = false;\n"
        "    ws.onmessage = (ev) => {\n"
        "      const msg = JSON.parse(String(ev.data));\n"
        "      console.error('S5:ws_msg', sid, msg.type);\n"
        "      assert.ok(!String(ev.data).includes('live-loopback-secret-token'));\n"
        "      if (msg.type === 'ready') { assert.equal(msg.sessionId, `shell-${sid}`); gotReady = true; }\n"
        "      else if (msg.type === 'output') { assert.ok(gotReady); resolve(msg.data); ws.close(1000); }\n"
        "    };\n"
        "  });\n"
        "  const [t1, t2, t3, httpRes, largeRes] = await Promise.all([\n"
        "    openTab('t1'), openTab('t2'), openTab('t3'),\n"
        "    fetch('/engine/sessions').then((r) => r.json()),\n"
        "    fetch('/engine/sessions/large-result').then((r) => r.arrayBuffer()),\n"
        "  ]);\n"
        "  console.error('S6:done_tabs');\n"
        "  assert.deepEqual([t1, t2, t3], ['echo:t1', 'echo:t2', 'echo:t3']);\n"
        "  assert.equal(httpRes.authed, true);\n"
        "  assert.equal(createHash('sha256').update(Buffer.from(largeRes)).digest('hex'), settings.digest);\n"
        "  transport.wake();\n"
        "  await r1.cancel(); await r2.cancel();\n"
        "  uninstall();\n"
        "  console.log('LIVE_PQ_MUX_OK');\n"
        "} finally { transport.close(); }\n"
    )
    reader = None
    process = None
    try:
        async with aiohttp.ClientSession() as http:
            ws = await http.ws_connect(relay.make_url("/relay/v1/ws"), protocols=["kollab-relay/1"])
            challenge = await ws.receive_json()
            host._session_id = secrets.token_hex(16)
            signed = relay_service._registration_message(
                origin, challenge["nonce"], host.public_key, host.state.room, host._session_id
            )
            await ws.send_json(
                {
                    "type": "register",
                    "key": host.public_key,
                    "room": host.state.room,
                    "session": host._session_id,
                    "signature": host._store.key.sign(signed).signature.hex(),
                }
            )
            assert (await ws.receive_json())["type"] == "registered"
            host._set_peers(await ws.receive_json())
            host._state, host._ws, host._closed = "online", ws, False
            host.state.origin = origin

            peer_ready = asyncio.Event()

            async def pump_ws():
                async for message in ws:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        await host._handle_frame(json.loads(message.data))
                        if host.peers():
                            peer_ready.set()

            reader = asyncio.create_task(pump_ws())
            settings = {
                "socket": str(phone_relay.make_url("/relay/v1/ws")).replace("http:", "ws:"),
                "digest": hashlib.sha256(bundle).hexdigest(),
                "identity": {
                    "id": identifier,
                    "room": host.state.room,
                    "host": host.public_key,
                    "expires": int(time.time()) + 300,
                    "seed": secrets.token_hex(32),
                    "approved": False,
                },
            }
            process = await asyncio.create_subprocess_exec(
                "node",
                "--experimental-strip-types",
                str(script),
                json.dumps(settings),
                cwd=FRONTEND,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            async with asyncio.timeout(15):
                await peer_ready.wait()
            await manager.approve(identifier, host.peers()[0]["key"])
            out_chunks: list[bytes] = []
            err_chunks: list[bytes] = []

            async def _drain(stream, bucket):
                while data := await stream.read(4096):
                    bucket.append(data)

            out_task = asyncio.create_task(_drain(process.stdout, out_chunks))
            err_task = asyncio.create_task(_drain(process.stderr, err_chunks))
            try:
                await asyncio.wait_for(process.wait(), timeout=20)
            except TimeoutError:
                process.terminate()
                await process.wait()
                await asyncio.gather(out_task, err_task, return_exceptions=True)
                raise AssertionError(
                    f"Timed out! stdout={b''.join(out_chunks).decode()!r} stderr={b''.join(err_chunks).decode()!r}"
                ) from None
            await asyncio.gather(out_task, err_task)
            stdout = b"".join(out_chunks)
            stderr = b"".join(err_chunks)
            assert process.returncode == 0, stderr.decode() + stdout.decode()
            assert b"LIVE_PQ_MUX_OK" in stdout
    finally:
        if process and process.returncode is None:
            process.terminate()
            await process.wait()
        if reader:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        await manager.close()
        if phone_relay is not relay:
            await phone_relay.close()
        await relay.close()
