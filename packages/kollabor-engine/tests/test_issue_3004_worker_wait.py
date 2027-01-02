"""#3004: the engine waits for a voice worker as long as the worker's models come closer."""

import asyncio
import contextlib
from types import SimpleNamespace

import pytest
from kollabor_engine import voice_livekit
from kollabor_engine.voice_livekit import LiveKitRuntime


async def start(monkeypatch, lines):
    """Start a worker whose lines come fifteen minutes apart, on a clock that jumps. After the last one it is silent."""
    loop, ahead, lines = asyncio.get_running_loop(), [0.0], iter(lines)
    clock = loop.time
    monkeypatch.setattr(loop, "time", lambda: clock() + ahead[0])

    async def readline():
        line = next(lines, None)
        while True:
            ahead[0] += 900
            for _ in range(3):
                await asyncio.sleep(0)  # a limit that is over ends the wait here
            if line is not None:
                return line

    async def nothing(*_, **__):
        pass

    stdin = SimpleNamespace(write=lambda data: None, drain=nothing, close=lambda: None, wait_closed=nothing)
    process = SimpleNamespace(pid=1, stdin=stdin, stdout=SimpleNamespace(readline=readline), returncode=None)

    async def spawn(*_, **__):
        return process

    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "", worker_argv=["worker"])
    monkeypatch.setattr(voice_livekit.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(runtime, "_ensure_server", nothing)
    monkeypatch.setattr(runtime, "_kill_group", nothing)
    monkeypatch.setattr(runtime, "_drain", nothing)
    monkeypatch.setattr(runtime, "_log", lambda name: contextlib.nullcontext())
    return await runtime.start_session(SimpleNamespace(voice_session_id="v1", generation=1, computer=None))


@pytest.mark.asyncio
async def test_a_worker_whose_models_come_closer_is_waited_for(monkeypatch):
    handle = await start(monkeypatch, [b"WORKER_WAITING\n"] * 8 + [b"WORKER_READY -\n"])  # two hours
    assert handle is not None


@pytest.mark.asyncio
async def test_a_worker_that_says_nothing_is_ended(monkeypatch):
    with pytest.raises(TimeoutError):
        await start(monkeypatch, [b"WORKER_WAITING\n"])
