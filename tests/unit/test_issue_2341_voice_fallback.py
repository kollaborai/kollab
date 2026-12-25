"""A failed Voice job offers its configured Profile for explicit selection (#2341)."""

import pytest

from tests.unit.test_model_fallback import _agent


async def _voice_call_fails(plugin, message):
    """What the queue reports when a turn that began with the user's voice fails (#3506)."""
    await plugin._on_request_error({"message": message, "job": "voice"}, None)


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

    await _voice_call_fails(plugin, message)

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    notice = notices[0]["message"]
    assert "codex-loadout" in notice
    assert "Switch Voice with /profiles voice codex-loadout, then speak again." in notice
    assert "Automatic switching is disabled" in notice
    assert "/llm" not in notice
    assert profiles.active == "glm"
    assert plugin.config.get("kollabor.llm.jobs") == jobs_before


@pytest.mark.asyncio
async def test_voice_failure_without_fallback_says_none_is_set(monkeypatch):
    plugin, _, tap, profiles = await _agent(
        monkeypatch,
        {
            "kollabor.llm.jobs": {
                "default": {"fallback": "glm-loadout"},
                "voice": {"use": "codex-loadout"},
            }
        },
    )
    jobs_before = plugin.config.get("kollabor.llm.jobs")

    await _voice_call_fails(plugin, "Usage limit reached.")

    notices = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert len(notices) == 1
    assert "hit its usage limit" in notices[0]["message"]
    assert "No Voice fallback Profile is set" in notices[0]["message"]
    assert profiles.active == "glm"
    assert plugin.config.get("kollabor.llm.jobs") == jobs_before


@pytest.mark.asyncio
async def test_without_a_voice_profile_the_chats_own_fallback_is_offered(monkeypatch):
    """The Voice column is empty: the chat's own model answered, and failed (#3506)."""
    plugin, _, tap, _ = await _agent(
        monkeypatch, {"kollabor.llm.jobs": {"default": {"fallback": "codex-loadout"}}}
    )

    await _voice_call_fails(plugin, "Usage limit reached.")

    [notice] = [event for event in tap.get_snapshot() if event["type"] == "model_fallback"]
    assert "Select /llm codex-loadout explicitly" in notice["message"]
    assert "Voice" not in notice["message"]
