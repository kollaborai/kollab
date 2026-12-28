from types import SimpleNamespace

import pytest

from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_malformed_topic_does_not_hide_valid_session():
    plugin = ResumeConversationPlugin()
    plugin.config = None
    plugin.llm_service = SimpleNamespace(profile_manager=None)
    plugin.conversation_logger = SimpleNamespace(
        list_sessions=lambda: [
            {"session_id": "bad", "message_count": 4, "topics": [None]},
            {
                "session_id": "session_good",
                "message_count": 4,
                "topics": ["good"],
            },
        ]
    )

    conversations = await plugin.discover_conversations(limit=2)

    assert [item.session_id for item in conversations] == ["good"]
