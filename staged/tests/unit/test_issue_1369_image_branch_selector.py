from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_current_session_selector_accepts_structured_user_content():
    content = [
        {"type": "text", "text": "What is in this picture?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
    ]
    plugin = object.__new__(ResumeConversationPlugin)
    plugin.llm_service = SimpleNamespace(
        conversation_history=[
            SimpleNamespace(role="user", content=content, metadata={}),
            SimpleNamespace(role="assistant", content="A picture."),
        ]
    )
    plugin.discover_conversations = AsyncMock(return_value=[])

    result = await plugin._show_branch_session_selector()

    assert result.success is True
    sessions = result.ui_config.modal_config["sections"][0]["sessions"]
    assert sessions[0]["id"] == "current"
