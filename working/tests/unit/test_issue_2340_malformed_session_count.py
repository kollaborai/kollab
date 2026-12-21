from types import SimpleNamespace

import pytest

from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_malformed_message_count_does_not_hide_valid_sessions():
    plugin = ResumeConversationPlugin()
    plugin.config = None
    plugin.llm_service = SimpleNamespace(profile_manager=None)
    plugin.conversation_logger = SimpleNamespace(
        list_sessions=lambda: [
            {"message_count": "unknown"},
            {
                "session_id": "session_valid",
                "message_count": 4,
                "topics": ["working"],
            },
        ]
    )

    conversations = await plugin.discover_conversations(limit=2)

    assert [item.session_id for item in conversations] == ["valid"]
