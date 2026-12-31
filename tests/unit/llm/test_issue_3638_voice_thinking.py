"""How long the agent thinks in a talk: as in its chat, unless Settings > Voice says otherwise (#3638)."""

from types import SimpleNamespace

import pytest

from kollabor.llm.voice_turn import voice_provider
from tests.unit.llm.test_voice_turn import FakeApi


def with_pick(api, effort):
    """The Voice column of Providers names a pick with this thinking level of its own."""
    api.config = SimpleNamespace(
        get=lambda key, default=None: {
            "kollabor.llm.loadouts": {"quick": {"provider_profile": "chat", "model": "small", "effort": effort}},
            "kollabor.llm.jobs": {"voice": {"use": "quick"}},
        }.get(key, default)
    )
    profile = SimpleNamespace(
        name="chat", get_provider=lambda: "openai", get_model=lambda: "big", get_api_key=lambda: "key"
    )
    return SimpleNamespace(get_profile=lambda name: profile, list_profiles=lambda: [profile])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("thinking", "in_chat", "in_a_talk"),
    [
        ({"voice_reasoning": "chat"}, "high", "high"),
        ({}, "high", "high"),
        ({"voice_reasoning": "chat"}, None, None),
        ({"voice_reasoning": "low"}, None, "low"),
        ({"voice_reasoning": "off"}, "high", "low"),
        ({"voice_reasoning": "off"}, None, None),
    ],
)
async def test_how_long_it_thinks(thinking, in_chat, in_a_talk):
    api = FakeApi(effort=in_chat)
    async with voice_provider(api, None, thinking):
        assert api._provider.config.effort == in_a_talk
    assert api._provider.config.effort == in_chat, "the chat's own level comes back"


@pytest.mark.asyncio
@pytest.mark.parametrize(("own", "in_a_talk"), [("low", "low"), ("", "high")])
async def test_a_pick_in_the_voice_column_brings_its_own_level(own, in_a_talk):
    api = FakeApi(effort="high")
    async with voice_provider(api, with_pick(api, own), {"voice_reasoning": "chat"}):
        assert (api._provider.config.model, api._provider.config.effort) == ("small", in_a_talk)
    assert api._provider.config.effort == "high"
