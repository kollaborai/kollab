"""#3268: starting voice installs a missing livekit-server instead of showing an error."""

import asyncio
import threading

import pytest
from kollabor_engine.voice_livekit import LiveKitRuntime
from kollabor_voice import tools
from kollabor_voice.client import VoiceClient


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(tmp_path / "voice"))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("KOLLAB_VOICE_PYTHON", raising=False)
    return LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")


@pytest.mark.asyncio
async def test_the_first_voice_start_installs_the_server(runtime, monkeypatch):
    steps = []

    def install(name, root, wanted):
        steps.append(f"install {name}")
        copy = tools._own_copy(name, root)
        copy.parent.mkdir(parents=True)
        copy.touch(mode=0o755)

    async def ensure(client, progress):
        steps.append("voice service")

    monkeypatch.setattr(tools, "ensure_tool", install)
    monkeypatch.setattr(VoiceClient, "ensure", ensure)
    before = await runtime.prepare()
    assert (before.state, before.detail) == (
        "ready",
        "installs with the first voice session",
    )

    await runtime.ensure_runtime(steps.append)
    assert steps == [
        "Installing voice support (first time only, a few minutes)",
        "install livekit-server",
        "voice service",
    ]
    assert (await runtime.prepare()).detail == "starts with the first voice session"

    steps.clear()
    await runtime.ensure_runtime(steps.append)
    assert steps == ["voice service"]


@pytest.mark.asyncio
async def test_turning_voice_off_ends_the_download(runtime, monkeypatch):
    downloading, ended = threading.Event(), threading.Event()

    def install(name, root, wanted):
        downloading.set()
        while wanted():
            pass
        ended.set()

    monkeypatch.setattr(tools, "ensure_tool", install)
    start = asyncio.create_task(runtime.ensure_runtime(lambda _: None))
    assert await asyncio.to_thread(downloading.wait, 10)
    start.cancel()
    with pytest.raises(asyncio.CancelledError):
        await start
    assert await asyncio.to_thread(ended.wait, 10)
