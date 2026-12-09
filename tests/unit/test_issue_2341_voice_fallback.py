"""A failed Voice job offers its configured Profile for explicit selection (#2341)."""

import pytest

from tests.unit.test_model_fallback import _agent, _native_turn_fails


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
                "voice": {"fallback": "codex-loadout"},
            }
        },
    )

    await _native_turn_fails(plugin, message, job="voice")

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    notice = notices[0]["message"]
    assert "codex-loadout" in notice
    assert "/profiles" in notice and "Voice" in notice
    assert "/llm" not in notice
    assert profiles.active == "glm"


@pytest.mark.asyncio
async def test_voice_failure_without_fallback_says_none_is_set(monkeypatch):
    plugin, _, tap, profiles = await _agent(
        monkeypatch, {"kollabor.llm.jobs": {"default": {"fallback": "glm-loadout"}}}
    )

    await _native_turn_fails(plugin, "Usage limit reached.", job="voice")

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    assert "hit its usage limit" in notices[0]["message"]
    assert "no Voice fallback Profile is set" in notices[0]["message"]
    assert profiles.active == "glm"
