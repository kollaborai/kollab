from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from plugins.resume_conversation_plugin import ResumeConversationPlugin


def _plugin(history: list[object]) -> ResumeConversationPlugin:
    plugin = object.__new__(ResumeConversationPlugin)
    plugin.llm_service = SimpleNamespace(
        conversation_history=history,
        session_stats={"messages": len(history)},
    )
    plugin.conversation_manager = SimpleNamespace(messages=[])
    state_service = SimpleNamespace(
        branch_conversation=AsyncMock(
            side_effect=AssertionError("saved branch used")
        )
    )
    plugin.event_bus = SimpleNamespace(get_service=Mock(return_value=state_service))
    plugin.renderer = None
    plugin.logger = Mock()
    plugin._ensure_conversation_manager = Mock(return_value=True)
    return plugin


@pytest.mark.asyncio
async def test_current_branch_preserves_structured_message_payload_in_direct_and_modal_paths():
    content = [
        {"type": "text", "text": "What is in this picture?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
    ]
    message = SimpleNamespace(role="user", content=content, metadata={})
    plugin = _plugin([message, SimpleNamespace(role="assistant", content="Answer")])

    direct = await plugin._execute_branch_from_session("current", 0)

    assert direct.success is True
    assert plugin.llm_service.conversation_history == [message]
    assert plugin.llm_service.conversation_history[0].content is content

    modal_plugin = _plugin([message, SimpleNamespace(role="assistant", content="Answer")])
    await modal_plugin._handle_modal_command(
        {
            "command": {
                "action": "branch_execute",
                "metadata": {"session_id": "current", "message_index": 0},
            }
        },
        None,
    )

    assert modal_plugin.llm_service.conversation_history == [message]
    assert modal_plugin.llm_service.conversation_history[0].content is content
    assert modal_plugin.event_bus.get_service.return_value.branch_conversation.await_count == 0


@pytest.mark.asyncio
async def test_current_branch_selectors_hide_hidden_messages_in_direct_and_modal_paths():
    visible = SimpleNamespace(role="user", content="Keep this", metadata={})
    hidden = SimpleNamespace(
        role="user",
        content="Greet the user.",
        metadata={"hidden": True},
    )
    plugin = _plugin([hidden, visible])

    plugin.discover_conversations = AsyncMock(return_value=[])
    current_selector = await plugin.handle_branch(SimpleNamespace(args=[]))
    current_title = current_selector.ui_config.modal_config["sections"][0][
        "sessions"
    ][0]["title"]
    assert "Greet the user." not in current_title

    direct = await plugin.handle_branch(SimpleNamespace(args=["current"]))
    direct_sessions = direct.ui_config.modal_config["sections"][0]["sessions"]
    assert all("Greet the user." not in item["title"] for item in direct_sessions)

    modal = await plugin._handle_modal_command(
        {
            "command": {
                "action": "branch_select_session",
                "metadata": {"session_id": "current"},
            }
        },
        None,
    )
    modal_sessions = modal["show_modal"]["sections"][0]["sessions"]
    assert all("Greet the user." not in item["title"] for item in modal_sessions)


@pytest.mark.asyncio
async def test_current_branch_modal_display_omits_hidden_messages():
    hidden = {
        "role": "user",
        "content": "Greet the user.",
        "metadata": {"hidden": True},
    }
    visible = {"role": "user", "content": "Keep this", "metadata": {}}
    plugin = _plugin([hidden, visible])

    result = await plugin._handle_modal_command(
        {
            "command": {
                "action": "branch_execute",
                "metadata": {"session_id": "current", "message_index": 1},
            }
        },
        None,
    )

    assert all("Greet the user." not in item[1] for item in result["display_messages"])
    assert any("Keep this" in item[1] for item in result["display_messages"])
