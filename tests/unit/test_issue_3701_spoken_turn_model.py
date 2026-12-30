"""What you say is answered by the model that the chat has now, not the one it had when the talk began (#3701)."""

import pytest

from kollabor.llm.voice_turn import voice_provider
from tests.unit.test_voice_quick_model import make_world

AT_THE_START = {"voice_provider_profile_id": "main"}  # the engine writes this down when a talk begins


async def switch(api, pm, name):
    """The person picks another model for the chat, in the middle of the talk."""
    assert await api.reinitialize_provider(pm.get_profile(name))
    api.reinits.clear()


@pytest.mark.asyncio
async def test_a_model_picked_during_a_talk_answers_the_next_line():
    api, pm = make_world()
    await switch(api, pm, "orr")
    async with voice_provider(api, pm, AT_THE_START):
        assert (api._profile.name, api._provider.model) == ("orr", "old-or-model")
    assert (api._profile.name, api.reinits) == ("orr", []), "nothing to switch, and nothing to switch back"


@pytest.mark.asyncio
async def test_the_voice_column_still_wins():
    api, pm = make_world("quick", {"quick": {"provider_profile": "main", "model": "mini-chat"}})
    await switch(api, pm, "orr")
    async with voice_provider(api, pm, AT_THE_START):
        assert (api._profile.name, api._provider.model) == ("main", "mini-chat")
    assert (api._profile.name, api._provider.model) == ("orr", "old-or-model")
