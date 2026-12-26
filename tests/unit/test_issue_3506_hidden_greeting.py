"""Turning voice on is no message to the other agents (#3506)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub.plugin import HubPlugin


@pytest.mark.asyncio
async def test_the_hidden_greeting_is_not_mirrored_and_spoken_words_are():
    hub = HubPlugin()
    hub._started, hub._cli_args = True, None
    hub._identity = SimpleNamespace(state="idle", identity="ruby")
    peers = [SimpleNamespace(identity="opal")]
    hub._presence = SimpleNamespace(discover_agents_async=AsyncMock(return_value=peers))
    hub._deliver_to_agent = AsyncMock()

    async def hear(words, **origin):
        said = {"message": words, "origin_context": {"source": "livekit_voice", **origin}}
        await hub._broadcast_user_input(said, SimpleNamespace(source="web"))

    await hear("The user just turned voice on. Greet them briefly.", voice_hidden=True)
    hub._deliver_to_agent.assert_not_awaited()
    await hear("What folder are we in?")
    hub._deliver_to_agent.assert_awaited_once()
