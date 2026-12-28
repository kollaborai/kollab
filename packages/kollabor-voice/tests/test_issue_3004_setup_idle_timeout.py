"""A setup heartbeat must not count as movement when its work has stopped."""

import asyncio
import itertools
import types

import pytest
from kollabor_voice import client as client_module
from kollabor_voice.client import VoiceClient
from kollabor_voice.control import VoiceError


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        self.now += 600
        return self.now


@pytest.mark.asyncio
async def test_setup_heartbeat_without_progress_times_out(tmp_path, monkeypatch):
    async def call(self, op, **_):
        raise OSError("service has not started")

    real_sleep = asyncio.sleep

    async def at_once(_seconds):
        await real_sleep(0)

    ticks = itertools.count()
    monkeypatch.setattr(VoiceClient, "call", call)
    monkeypatch.setattr(VoiceClient, "launch", lambda self: None)
    monkeypatch.setattr(
        VoiceClient,
        "setup_status",
        lambda self: {"state": "downloading", "detail": "stalled", "downloaded": 10, "updated_at": next(ticks)},
    )
    monkeypatch.setattr(client_module, "time", Clock())
    monkeypatch.setattr(
        client_module,
        "asyncio",
        types.SimpleNamespace(**{**vars(asyncio), "sleep": at_once}),
    )

    with pytest.raises(VoiceError, match="setup timed out"):
        await asyncio.wait_for(VoiceClient(tmp_path).ensure(lambda _: None), timeout=0.1)
