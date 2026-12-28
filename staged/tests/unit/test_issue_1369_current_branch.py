from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from plugins.resume_conversation_plugin import ResumeConversationPlugin
from tests.unit.commands.test_issue_1033_branch_current import (
    _live_message,
    _plugin_with_real_manager,
)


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


def _saved_plugin(tmp_path, rows):
    """A plugin whose live conversation also has a saved session (#1033)."""
    live = [_live_message(*row) for row in rows]
    return _plugin_with_real_manager(tmp_path, rows, live)[0]


@pytest.mark.asyncio
async def test_current_branch_preserves_structured_message_payload_in_direct_and_modal_paths(
    tmp_path,
):
    content = [
        {"type": "text", "text": "What is in this picture?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
    ]
    rows = [("user", content, {}), ("assistant", "Answer", {})]
    plugin = _saved_plugin(tmp_path / "direct", rows)

    direct = await plugin._execute_branch_from_session("current", 0)

    assert direct.success is True, direct.message
    assert [m.content for m in plugin.llm_service.conversation_history] == [content]

    modal_plugin = _saved_plugin(tmp_path / "modal", rows)
    await modal_plugin._handle_modal_command(
        {
            "command": {
                "action": "branch_execute",
                "metadata": {"session_id": "current", "message_index": 0},
            }
        },
        None,
    )

    assert [m.content for m in modal_plugin.llm_service.conversation_history] == [content]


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
async def test_current_branch_modal_display_omits_hidden_messages(tmp_path):
    plugin = _saved_plugin(
        tmp_path,
        [("user", "Greet the user.", {"hidden": True}), ("user", "Keep this", {})],
    )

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
