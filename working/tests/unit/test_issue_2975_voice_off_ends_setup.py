"""#2975: the terminal says that it waits for the voice setup only until /voice off, so the setup can end."""

import asyncio
from types import SimpleNamespace

import pytest

from plugins.voice_plugin import VoicePlugin


@pytest.mark.asyncio
async def test_the_terminal_waits_for_the_setup_only_while_voice_is_on(tmp_path, monkeypatch):
    import kollabor_voice.client as client_module

    loading = {"ready": False, "state": "downloading", "detail": "whisper-base / model.bin"}

    async def answer(*args, **kwargs):
        return loading

    client = SimpleNamespace(root=tmp_path, ensure=answer, call=answer)
    monkeypatch.setattr(client_module, "VoiceClient", lambda: client)
    plugin = VoicePlugin(event_bus=SimpleNamespace(get_service=lambda name: None), config={})
    plugin.requested = True
    monkeypatch.setattr(plugin, "_refresh", lambda: None)
    mark = tmp_path / "wanted"
    run = asyncio.create_task(plugin._run())
    for _ in range(2):  # said again and again, not once
        async with asyncio.timeout(10):
            while not mark.exists():
                await asyncio.sleep(0.02)
        mark.unlink()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    mark.unlink(missing_ok=True)
    await asyncio.sleep(0.6)
    assert not mark.exists()
