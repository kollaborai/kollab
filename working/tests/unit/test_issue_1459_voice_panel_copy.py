"""The browser Voice Settings panel does not advertise terminal commands."""

from types import SimpleNamespace

import pytest

from kollabor.panels.voice import VoicePanel
from plugins.voice_plugin import VoicePlugin


@pytest.mark.asyncio
async def test_voice_state_help_does_not_direct_users_to_terminal(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(tmp_path))
    monkeypatch.setenv("KOLLAB_PROMPT_OVERRIDES_DIR", str(tmp_path / "prompts"))
    services = {}
    bus = SimpleNamespace(
        get_service=services.get,
        register_service=services.__setitem__,
    )
    services["voice_plugin"] = VoicePlugin(event_bus=bus)

    panel = await VoicePanel().describe(SimpleNamespace(_event_bus=bus), {})
    help_text = next(
        field["help"]
        for section in panel["sections"]
        for field in section["fields"]
        if field["path"] == "voice_state"
    )

    assert "terminal" not in help_text.lower()
    assert "/voice" not in help_text
