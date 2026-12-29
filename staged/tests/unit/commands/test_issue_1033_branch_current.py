from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_ai import ConversationManager
from kollabor_ai.message_content import content_to_text
from kollabor_events.data_models import ConversationMessage
from plugins.resume_conversation_plugin import ResumeConversationPlugin

SOURCE_SESSION_ID = "issue-1033-live-source"


class _Config:
    def __init__(self, conversations_dir: Path):
        self._conversations_dir = conversations_dir

    def get(self, _key, default=None):
        return default


def _add_manager_message(
    manager: ConversationManager,
    role: str,
    content,
    metadata: dict | None = None,
) -> None:
    manager.add_message(
        role,
        content_to_text(content),
        metadata=deepcopy(metadata or {}),
    )


def _live_message(role: str, content, metadata: dict | None = None):
    return ConversationMessage(
        role=role,
        content=deepcopy(content),
        metadata=deepcopy(metadata or {}),
    )


def _plugin_with_real_manager(
    tmp_path: Path,
    manager_rows: list[tuple[str, object, dict]],
    live_rows: list[ConversationMessage],
    *,
    is_processing: bool = False,
):
    manager = ConversationManager(_Config(tmp_path / "conversations"))
    manager.current_session_id = SOURCE_SESSION_ID
    for role, content, metadata in manager_rows:
        _add_manager_message(manager, role, content, metadata)

    history = list(live_rows)
    api_service = SimpleNamespace(set_session_id=Mock())
    llm_service = SimpleNamespace(
        conversation_manager=manager,
        conversation_history=history,
        session_stats={"messages": len(history)},
        api_service=api_service,
        is_processing=is_processing,
    )

    state_service = object.__new__(LocalStateService)
    state_service._llm_service = llm_service
    state_service.chat_stream = SimpleNamespace(publish_conversation_reset=Mock())

    @asynccontextmanager
    async def ownership(action: str):
        assert action == "branch"
        yield None, False, lambda: None

    state_service._conversation_ownership = ownership
    branch_calls = []
    branch_conversation = state_service.branch_conversation

    async def record_branch(session_id: str, branch_index: int):
        branch_calls.append((session_id, branch_index))
        return await branch_conversation(session_id, branch_index)

    state_service.branch_conversation = record_branch

    plugin = object.__new__(ResumeConversationPlugin)
    plugin.conversation_manager = manager
    plugin.llm_service = llm_service
    plugin.event_bus = SimpleNamespace(get_service=lambda _name: state_service)
    plugin.renderer = SimpleNamespace(
        message_coordinator=SimpleNamespace(display_message_sequence=Mock())
    )
    plugin.logger = Mock()
    plugin._ensure_conversation_manager = lambda: True
    return plugin, state_service, manager, llm_service, branch_calls


def _capture_source_save(manager: ConversationManager, captured: dict) -> None:
    save_session = manager.save_session
    source_path = manager.conversations_dir / f"{SOURCE_SESSION_ID}.jsonl"

    def save(session_id: str, **kwargs) -> bool:
        result = save_session(session_id, **kwargs)
        if session_id == SOURCE_SESSION_ID and result:
            captured["source_bytes"] = source_path.read_bytes()
        return result

    manager.save_session = save


def _rich_current_rows():
    image_content = [
        {"type": "text", "text": "What is in this picture?"},
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": "AA==",
            },
        },
    ]
    image_metadata = {
        "chat_stream_parts": [
            {"type": "text", "text": "What is in this picture?"},
            {"type": "image", "asset_id": "fixture-picture"},
        ]
    }
    hidden_metadata = {"hidden": True, "voice_turn_id": "voice-1033"}
    manager_rows = [
        ("system", "System prompt", {"system_initialization": True}),
        ("user", image_content, image_metadata),
        ("user", "Greet the user privately.", hidden_metadata),
        ("assistant", "The picture is blue.", {}),
        ("assistant", "This is after the selected message.", {}),
    ]
    live_rows = [
        _live_message(role, content, metadata)
        for role, content, metadata in manager_rows
    ]
    return manager_rows, live_rows, image_content


def test_structured_branch_content_keeps_training_export_textual(tmp_path: Path):
    image_content = [
        {"type": "text", "text": "What is in this picture?"},
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": "AA==",
            },
        },
    ]
    manager = ConversationManager(_Config(tmp_path / "conversations"))
    manager.messages = [
        {"role": "user", "content": image_content},
        {"role": "assistant", "content": "The picture is blue."},
    ]

    assert manager.export_for_training() == [
        {
            "instruction": content_to_text(image_content),
            "response": "The picture is blue.",
        }
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["typed", "modal"])
async def test_current_branch_preserves_source_and_rich_history_for_both_entry_points(
    tmp_path: Path, entry: str
):
    manager_rows, live_rows, image_content = _rich_current_rows()
    plugin, state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )
    saved = {}
    _capture_source_save(manager, saved)
    selector = await plugin._show_branch_point_selector("current")
    selector_items = selector.ui_config.modal_config["sections"][0]["sessions"]
    assert [item["metadata"]["message_index"] for item in selector_items] == [
        1,
        3,
        4,
    ]

    if entry == "typed":
        result = await plugin.handle_branch(SimpleNamespace(args=["current", "3"]))
        assert result.success is True
        displayed = (
            plugin.renderer.message_coordinator.display_message_sequence.call_args.args[
                0
            ]
        )
    else:
        result = await plugin._handle_modal_command(
            {
                "command": {
                    "action": "branch_execute",
                    "metadata": {"session_id": "current", "message_index": 3},
                }
            },
            None,
        )
        displayed = result["display_messages"]

    assert branch_calls == [(SOURCE_SESSION_ID, 3)]
    assert manager.current_session_id != SOURCE_SESSION_ID
    assert len(llm_service.conversation_history) == 4
    assert llm_service.conversation_history[-1].content == "The picture is blue."
    assert llm_service.conversation_history[1].content == image_content
    assert all("Greet the user privately." not in str(item) for item in displayed)
    assert state_service.chat_stream.publish_conversation_reset.called
    assert (
        saved["source_bytes"]
        == (manager.conversations_dir / f"{SOURCE_SESSION_ID}.jsonl").read_bytes()
    )

    original = ConversationManager(_Config(manager.conversations_dir))
    assert original.load_session(SOURCE_SESSION_ID) is True
    assert len(original.messages) == len(manager_rows)
    assert original.messages[1]["content"] == image_content
    assert original.messages[-1]["content"] == "This is after the selected message."

    branch = ConversationManager(_Config(manager.conversations_dir))
    assert branch.load_session(manager.current_session_id) is True
    assert branch.messages[1]["content"] == image_content


@pytest.mark.asyncio
async def test_current_branch_maps_compacted_live_index_to_saved_message_identity(
    tmp_path: Path,
):
    image_content = [
        {"type": "text", "text": "Check this image."},
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": "AQ==",
            },
        },
    ]
    image_metadata = {
        "chat_stream_parts": [{"type": "image", "asset_id": "compact-image"}]
    }
    summary_metadata = {
        "context_compaction": True,
        "compaction_id": "compaction-1033",
    }
    manager_rows = [
        ("system", "System prompt", {"system_initialization": True}),
        ("user", "A message summarized during compaction.", {"request_id": "old"}),
        ("user", image_content, image_metadata),
        ("user", "Compacted context summary", summary_metadata),
        ("assistant", "Tail after summary", {}),
    ]
    live_rows = [
        _live_message("system", "System prompt", {"system_initialization": True}),
        _live_message("user", image_content, image_metadata),
        _live_message("user", "Compacted context summary", summary_metadata),
        _live_message("assistant", "Tail after summary", {}),
    ]
    plugin, _state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )

    result = await plugin.handle_branch(SimpleNamespace(args=["current", "2"]))

    assert result.success is True
    assert branch_calls == [(SOURCE_SESSION_ID, 3)]
    assert len(llm_service.conversation_history) == 4
    assert llm_service.conversation_history[3].content == "Compacted context summary"
    assert llm_service.conversation_history[2].content == image_content
    assert manager.current_session_id != SOURCE_SESSION_ID


@pytest.mark.asyncio
async def test_current_branch_save_failure_leaves_live_session_untouched(
    tmp_path: Path,
):
    manager_rows = [("user", "Current message", {})]
    live_rows = [_live_message("user", "Current message")]
    plugin, _state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )
    manager.save_session = Mock(return_value=False)

    result = await plugin.handle_branch(SimpleNamespace(args=["current", "0"]))

    assert result.success is False
    assert "save" in result.message.lower()
    assert manager.current_session_id == SOURCE_SESSION_ID
    assert [message.content for message in llm_service.conversation_history] == [
        "Current message"
    ]
    assert branch_calls == []


@pytest.mark.asyncio
async def test_current_branch_rejects_bad_index_and_running_turn_before_save(
    tmp_path: Path,
):
    manager_rows = [("user", "Current message", {})]
    live_rows = [_live_message("user", "Current message")]
    plugin, _state_service, manager, _llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )
    save_session = Mock(return_value=True)
    manager.save_session = save_session

    bad_index = await plugin.handle_branch(SimpleNamespace(args=["current", "9"]))
    assert bad_index.success is False
    assert save_session.call_count == 0

    plugin.llm_service.is_processing = True
    running_turn = await plugin.handle_branch(SimpleNamespace(args=["current", "0"]))
    assert running_turn.success is False
    assert save_session.call_count == 0
    assert branch_calls == []
    assert manager.current_session_id == SOURCE_SESSION_ID
    assert plugin.llm_service.conversation_history[0].content == "Current message"


@pytest.mark.asyncio
async def test_current_branch_refuses_ambiguous_saved_message_identity(tmp_path: Path):
    manager_rows = [
        ("system", "System prompt", {"system_initialization": True}),
        ("user", "same message", {}),
        ("user", "same message", {}),
    ]
    live_rows = [
        _live_message("system", "System prompt", {"system_initialization": True}),
        _live_message("user", "same message"),
    ]
    plugin, _state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )
    save_session = Mock(return_value=True)
    manager.save_session = save_session

    result = await plugin.handle_branch(SimpleNamespace(args=["current", "1"]))

    assert result.success is False
    assert "identity" in result.message.lower() or "match" in result.message.lower()
    assert save_session.call_count == 0
    assert branch_calls == []
    assert manager.current_session_id == SOURCE_SESSION_ID
    assert len(manager.messages) == 3
    assert len(llm_service.conversation_history) == 2


def test_failed_structured_session_save_keeps_existing_transcript_unchanged(
    tmp_path: Path,
):
    manager = ConversationManager(_Config(tmp_path / "conversations"))
    manager.current_session_id = SOURCE_SESSION_ID
    _add_manager_message(manager, "user", "Current message")
    source_path = manager.conversations_dir / f"{SOURCE_SESSION_ID}.jsonl"

    assert manager.save_session(SOURCE_SESSION_ID) is True
    original_bytes = source_path.read_bytes()
    original_metadata = deepcopy(manager.conversation_metadata)
    message_uuid = manager.messages[0]["uuid"]

    saved = manager.save_session(
        SOURCE_SESSION_ID,
        message_content_overrides={message_uuid: object()},
    )

    assert saved is False
    assert source_path.read_bytes() == original_bytes
    assert manager.conversation_metadata == original_metadata
    assert list(manager.conversations_dir.glob(".*.tmp")) == []


@pytest.mark.asyncio
async def test_saved_branch_state_path_refuses_running_turn():
    state_service = object.__new__(LocalStateService)
    state_service._llm_service = SimpleNamespace(is_processing=True)

    with pytest.raises(ValueError, match="turn is running"):
        await state_service.branch_conversation("saved-source", 0)


@pytest.mark.asyncio
async def test_failed_branch_session_save_restores_original_live_conversation(
    tmp_path: Path,
):
    manager_rows = [
        ("user", "Selected message", {}),
        ("assistant", "Tail after selection", {}),
    ]
    live_rows = [
        _live_message("user", "Selected message"),
        _live_message("assistant", "Tail after selection"),
    ]
    plugin, _state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )
    save_session = manager.save_session
    attempted_branch_ids = []

    def fail_branch_save(session_id: str, **kwargs) -> bool:
        if session_id == SOURCE_SESSION_ID:
            return save_session(session_id, **kwargs)
        attempted_branch_ids.append(session_id)
        return False

    manager.save_session = fail_branch_save

    result = await plugin.handle_branch(SimpleNamespace(args=["current", "0"]))

    assert result.success is False
    assert branch_calls == [(SOURCE_SESSION_ID, 0)]
    assert len(attempted_branch_ids) == 1
    assert manager.current_session_id == SOURCE_SESSION_ID
    assert [message.content for message in llm_service.conversation_history] == [
        "Selected message",
        "Tail after selection",
    ]
    assert not (manager.conversations_dir / f"{attempted_branch_ids[0]}.jsonl").exists()


@pytest.mark.asyncio
async def test_current_branch_accepts_what_a_running_app_adds_to_live_messages(
    tmp_path: Path,
):
    """The app renders the system prompt again and adds metadata to live messages only."""
    user = {"request_id": "request-1", "turn_id": "turn-1"}
    manager_rows = [
        ("system", "First system prompt", {"system_initialization": True}),
        ("user", "first question", user),
        ("assistant", "first answer", {"turn_id": "turn-1"}),
        ("user", "second question", {"request_id": "request-2", "turn_id": "turn-2"}),
        ("assistant", "second answer", {"turn_id": "turn-2"}),
    ]
    live_rows = [_live_message(*row) for row in manager_rows]
    live_rows[0].content = "Hub agent system prompt"
    live_rows[1].metadata["injected_context"] = "session context"
    live_rows[1].metadata["chat_stream_outcome"] = "completed"
    plugin, _state_service, manager, llm_service, branch_calls = (
        _plugin_with_real_manager(tmp_path, manager_rows, live_rows)
    )

    result = await plugin.handle_branch(SimpleNamespace(args=["current", "2"]))

    assert result.success is True, result.message
    assert branch_calls == [(SOURCE_SESSION_ID, 2)]
    assert [m.content for m in llm_service.conversation_history] == [
        "Hub agent system prompt",
        "first question",
        "first answer",
    ]
    original = ConversationManager(_Config(manager.conversations_dir))
    assert original.load_session(SOURCE_SESSION_ID) is True
    assert original.messages[-1]["content"] == "second answer"
