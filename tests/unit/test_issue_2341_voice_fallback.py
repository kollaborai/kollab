"""A failed Voice job offers its configured Profile for explicit selection (#2341)."""

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.llm.voice_aside import VoiceAside
from kollabor_events.models import EventType
from kollabor_tui.display_tap import publish_semantic
from tests.unit.test_model_fallback import _agent


async def _voice_call_fails(monkeypatch, plugin, bus, message):
    async def dispatch(event_type, data, source):
        assert event_type == EventType.LLM_REQUEST_ERROR
        assert source == "llm_service"
        assert data["job"] == "voice"
        await plugin._on_request_error(data, None)
        return {}

    async def fail(*args, **kwargs):
        raise RuntimeError(message)

    bus.emit_with_hooks = dispatch
    monkeypatch.setattr("kollabor.llm.voice_aside.quick_model_reply", fail)
    service = object.__new__(LLMService)
    service.event_bus = bus
    service.api_service = None
    service.profile_manager = bus.get_service("profile_manager")
    return await VoiceAside().answer(
        "How is it going?",
        "voice-turn",
        [],
        service._ask_voice_model,
        lambda kind, **fields: publish_semantic(bus, kind, **fields),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "message",
    [
        "Usage limit reached for 5 hour.",
        "Rate limit exceeded. Please try again later.",
        "Authentication required. Please sign in.",
    ],
)
async def test_voice_failure_offers_voice_profile_without_switching(monkeypatch, message):
    plugin, _, tap, profiles = await _agent(
        monkeypatch,
        {
            "kollabor.llm.jobs": {
                "default": {"fallback": "glm-loadout"},
                "voice": {"use": "glm-loadout", "fallback": "codex-loadout"},
            }
        },
    )
    jobs_before = plugin.config.get("kollabor.llm.jobs")

    assert not await _voice_call_fails(monkeypatch, plugin, plugin.event_bus, message)

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    notice = notices[0]["message"]
    assert "codex-loadout" in notice
    assert "Set Voice to Profile 'codex-loadout'" in notice
    assert "PUT /jobs request" in notice
    assert "Automatic switching is disabled" in notice
    assert "/llm" not in notice
    assert profiles.active == "glm"
    assert plugin.config.get("kollabor.llm.jobs") == jobs_before


@pytest.mark.asyncio
async def test_voice_failure_without_fallback_says_none_is_set(monkeypatch):
    plugin, _, tap, profiles = await _agent(
        monkeypatch, {"kollabor.llm.jobs": {"default": {"fallback": "glm-loadout"}}}
    )
    jobs_before = plugin.config.get("kollabor.llm.jobs")

    assert not await _voice_call_fails(
        monkeypatch, plugin, plugin.event_bus, "Usage limit reached."
    )

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    assert "hit its usage limit" in notices[0]["message"]
    assert "No Voice fallback Profile is set" in notices[0]["message"]
    assert profiles.active == "glm"
    assert plugin.config.get("kollabor.llm.jobs") == jobs_before
