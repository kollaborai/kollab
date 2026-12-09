import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from kollabor_ai.loadout_manager import Loadout
from kollabor_ai.providers.registry import ProviderRegistry
from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_search_conversations_generates_titles_in_one_utility_request():
    plugin = ResumeConversationPlugin()
    plugin.config = {"kollabor.llm.jobs": {"utility": {"use": "Utility"}}}
    plugin.llm_service = SimpleNamespace(
        profile_manager=SimpleNamespace(
            get_profile=lambda name: SimpleNamespace(
                to_dict=lambda: {"provider": "openai", "model": name}
            )
        )
    )
    sessions = [
        {
            "session_id": f"session_{index}",
            "message_count": 4,
            "topics": [f"topic {index}"],
            "preview_messages": [
                {"role": "user", "content": f"search message {index}"}
            ],
        }
        for index in range(3)
    ]
    plugin.conversation_logger = SimpleNamespace(
        search_sessions=lambda _query: sessions
    )
    provider = SimpleNamespace(
        call=AsyncMock(
            return_value=json.dumps(["Title 0", "Title 1", "Title 2"])
        )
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
        result = await plugin._search_conversations("question")

    assert result.success
    provider.call.assert_awaited_once()
    prompt = provider.call.await_args.kwargs["messages"][0]["content"]
    assert all(f"search message {index}" in prompt for index in range(3))


@pytest.mark.asyncio
async def test_malformed_topic_does_not_hide_valid_search_results():
    plugin = ResumeConversationPlugin()
    plugin.config = None
    plugin.llm_service = SimpleNamespace(profile_manager=None)
    plugin.conversation_logger = SimpleNamespace(
        search_sessions=lambda _query: [
            {"session_id": "bad", "topics": [None]},
            {"session_id": "session_good", "topics": ["good"]},
        ]
    )

    result = await plugin._search_conversations("question")

    assert result.success
    sessions = result.ui_config.modal_config["sections"][0]["sessions"]
    assert [session["metadata"]["session_id"] for session in sessions] == [
        "bad",
        "good",
    ]
