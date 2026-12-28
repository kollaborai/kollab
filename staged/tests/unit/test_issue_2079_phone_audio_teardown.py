"""Regressions for phone call replacement and bridge teardown."""

import asyncio
import base64

import pytest
from kollabor_engine import phone_audio
from kollabor_engine.phone_audio import (
    MAX_AUDIO_BYTES,
    MIC_BYTES,
    QUEUE_BYTES,
    PhoneAudioManager,
    PhoneCallError,
)

PHONE = "phone-a"
OLD_CALL = "a" * 32
NEW_CALL = "b" * 32
VOICE = "11111111-2222-3333-4444-555555555555"
NEW_VOICE = "22222222-2222-3333-4444-555555555555"
MIC = b"\x00\x01" * (MIC_BYTES // 2)


class Bridge:
    def __init__(self, *, output=b"", close_gate=None, send_error=None):
        self.output = bytearray(output)
        self.close_gate = close_gate
        self.send_error = send_error
        self.closed = False

    async def send_mic(self, n, pcm):
        if self.send_error is not None:
            raise self.send_error

    def take_output(self):
        output, self.output = bytes(self.output), bytearray()
        return output

    async def close(self):
        if self.close_gate is not None:
            await self.close_gate.wait()
        self.closed = True


@pytest.mark.asyncio
async def test_old_session_invalidation_does_not_kill_replacement_call(monkeypatch):
    monkeypatch.setattr(phone_audio, "SHUTDOWN_CAP_S", 0.01)
    old_started = asyncio.Event()
    release_old = asyncio.Event()

    async def opener(voice_session_id, generation):
        if generation == 0:
            old_started.set()
            try:
                await release_old.wait()
            except asyncio.CancelledError:
                await release_old.wait()
        return Bridge()

    manager = PhoneAudioManager(opener)
    old_session, new_session = object(), object()
    old_open = asyncio.create_task(
        manager.open(PHONE, old_session, OLD_CALL, VOICE, 0)
    )
    await old_started.wait()
    old_invalidation = asyncio.create_task(
        manager.invalidate(PHONE, cause="session_replaced", session=old_session)
    )
    await asyncio.sleep(0)

    replacement = asyncio.create_task(
        manager.open(PHONE, new_session, NEW_CALL, NEW_VOICE, 1)
    )
    await asyncio.sleep(0)
    release_old.set()
    results = await asyncio.gather(
        old_open, old_invalidation, replacement, return_exceptions=True
    )
    assert not isinstance(results[2], BaseException), results[2]
    assert manager._calls[PHONE].session is new_session
    await manager.shutdown()


@pytest.mark.asyncio
async def test_failed_open_waiter_is_settled_before_hung_bridge_close(monkeypatch):
    monkeypatch.setattr(phone_audio, "SHUTDOWN_CAP_S", 0.01)
    close_gate = asyncio.Event()
    opener_cancelled = asyncio.Event()
    opener_started = asyncio.Event()

    async def opener(voice_session_id, generation):
        opener_started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            opener_cancelled.set()
            return Bridge(close_gate=close_gate)

    manager = PhoneAudioManager(opener)
    session = object()
    opening = asyncio.create_task(manager.open(PHONE, session, OLD_CALL, VOICE, 0))
    await opener_started.wait()
    invalidation = asyncio.create_task(
        manager.invalidate(PHONE, cause="session_replaced", session=session)
    )
    await asyncio.sleep(0)
    await opener_cancelled.wait()
    await invalidation

    done, _ = await asyncio.wait({opening}, timeout=0.05)
    assert done, "open waiter remained pending behind bridge.close()"
    with pytest.raises((PhoneCallError, asyncio.CancelledError)):
        await opening
    close_gate.set()
    await manager.shutdown()


@pytest.mark.asyncio
async def test_odd_byte_queue_overflow_drops_aligned_pcm16(monkeypatch):
    payload = bytes(range(256)) * ((QUEUE_BYTES + 1 + 255) // 256)
    payload = payload[: QUEUE_BYTES + 1]
    bridge = Bridge(output=payload)

    async def opener(voice_session_id, generation):
        return bridge

    manager = PhoneAudioManager(opener)
    session = object()
    await manager.open(PHONE, session, OLD_CALL, VOICE, 0)
    response = await manager.tick(PHONE, session, OLD_CALL, 0, MIC)
    audio = base64.b64decode(response["audio"])
    assert audio == payload[2 : 2 + MAX_AUDIO_BYTES]
    assert response["dropped"] == 1
    await manager.shutdown()


@pytest.mark.asyncio
async def test_bridge_phone_call_error_code_survives_call_teardown():
    bridge = Bridge(send_error=PhoneCallError("call_stale"))

    async def opener(voice_session_id, generation):
        return bridge

    manager = PhoneAudioManager(opener)
    session = object()
    await manager.open(PHONE, session, OLD_CALL, VOICE, 0)
    with pytest.raises(PhoneCallError) as failure:
        await manager.tick(PHONE, session, OLD_CALL, 0, MIC)
    assert failure.value.code == "call_stale"
    await manager.shutdown()


@pytest.mark.asyncio
async def test_unscoped_invalidation_still_ends_every_phone_call():
    bridges = []

    async def opener(voice_session_id, generation):
        bridge = Bridge()
        bridges.append(bridge)
        return bridge

    manager = PhoneAudioManager(opener)
    session = object()
    await manager.open(PHONE, session, OLD_CALL, VOICE, 0)
    await manager.invalidate(PHONE, cause="revoked")
    assert PHONE not in manager._calls
    assert bridges[0].closed
    await manager.shutdown()
