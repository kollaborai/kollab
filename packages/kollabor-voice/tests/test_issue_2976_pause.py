"""#2976: a paused setup ends at once, and not only when nobody was heard from for a while."""

import asyncio
import os

import pytest
from kollabor_voice.client import waiting_for_setup
from kollabor_voice.control import SetupWanted, stop_setup, want_setup

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the local voice service needs macOS or Linux")


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("kollabor_voice.control.time.monotonic", lambda: now[0])

    def after(seconds):
        now[0] += seconds

    return after


def test_a_setup_ends_soon_after_somebody_stopped_it(tmp_path, clock):
    want_setup(tmp_path)
    wanted = SetupWanted(tmp_path, seconds=10)
    assert wanted()
    stop_setup(tmp_path)
    assert wanted(), "a chat that still waits has a moment to say so"
    clock(2.5)
    assert not wanted()


def test_a_stopped_setup_goes_on_for_whoever_still_waits(tmp_path, clock):
    want_setup(tmp_path)
    wanted = SetupWanted(tmp_path, seconds=10)
    assert wanted()
    stop_setup(tmp_path)
    assert wanted()
    clock(1)
    want_setup(tmp_path)  # the other chat, or Resume
    assert wanted()
    clock(9)
    assert wanted()
    clock(2)
    assert not wanted()


def test_a_setup_nobody_has_asked_for_yet_gets_the_whole_time(tmp_path, clock):
    wanted = SetupWanted(tmp_path, seconds=10)
    clock(9)
    assert wanted(), "the first sign may come late on a busy computer"
    clock(2)
    assert not wanted()
    stop_setup(tmp_path)  # and nothing to stop is no error


@pytest.mark.asyncio
async def test_a_chat_that_waits_says_so_again_after_a_stop(tmp_path):
    async with waiting_for_setup(tmp_path):
        async with asyncio.timeout(5):
            while not (tmp_path / "wanted").exists():
                await asyncio.sleep(0.01)
            stop_setup(tmp_path)
            while not (tmp_path / "wanted").exists():
                await asyncio.sleep(0.01)
