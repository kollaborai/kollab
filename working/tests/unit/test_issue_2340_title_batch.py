import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from kollabor_ai.loadout_manager import Loadout
from kollabor_ai.providers.registry import ProviderRegistry
from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_discover_conversations_generates_titles_in_one_utility_request():
    plugin = ResumeConversationPlugin()
    plugin.config = {"kollabor.llm.jobs": {"utility": {"use": "Utility"}}}
    plugin.llm_service = SimpleNamespace(
        profile_manager=SimpleNamespace(
            get_profile=lambda name: SimpleNamespace(
                to_dict=lambda: {"provider": "openai", "model": name}
            )
        )
    )
    plugin.conversation_logger = SimpleNamespace(
        list_sessions=lambda: [
            {
                "session_id": f"session_{index}",
                "message_count": 4,
                "topics": [f"topic {index}"],
                "preview_messages": [{"content": f"message {index}"}],
            }
            for index in range(3)
        ]
    )
    provider = SimpleNamespace(
        call=AsyncMock(return_value=json.dumps(["Title 0", "Title 1", "Title 2"]))
    )

    with patch(
        "kollabor_ai.loadout_manager.LoadoutManager.get",
        new=lambda _manager, name: Loadout(
            name=name, provider_profile=name, model=name
        ),
    ), patch(
        "kollabor_ai.providers.registry.create_config_from_profile",
        return_value=SimpleNamespace(model="Utility"),
    ), patch.object(
        ProviderRegistry, "get_provider", new=AsyncMock(return_value=provider)
    ):
        conversations = await plugin.discover_conversations(limit=3)

    assert [item.title for item in conversations] == ["Title 0", "Title 1", "Title 2"]
    assert provider.call.await_count == 1
