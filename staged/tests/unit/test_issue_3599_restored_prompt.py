from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_ai.conversation_logger import KollaborConversationLogger
from kollabor_ai.conversation_manager import ConversationManager
from kollabor_ai.system_prompt_builder import SystemPromptBuilder
from plugins.context_compaction_plugin import ContextCompactionPlugin
from plugins.resume_conversation_plugin import ResumeConversationPlugin


@pytest.mark.asyncio
async def test_reopened_prompt_is_rebuilt_hidden_and_survives_compaction(tmp_path):
    log = KollaborConversationLogger(tmp_path)
    await log.log_user_message("old instructions", user_context={"type": "system_initialization"})
    for number in range(4):
        parent = await log.log_user_message(f"request {number}")
        await log.log_assistant_message(f"answer {number}", parent)
    saved = log.session_file.read_text()
    config = SimpleNamespace(_conversations_dir=tmp_path, get=lambda _key, default=None: default)
    manager = ConversationManager(config, KollaborConversationLogger(tmp_path))
    builder = SystemPromptBuilder.__new__(SystemPromptBuilder)
    builder._rebuild_count = builder._build_count = 0
    builder._session_id = None
    builder.build = lambda: "current instructions with enabled skill"
    llm = SimpleNamespace(conversation_manager=manager, conversation_history=[])
    llm.rebuild_system_prompt = lambda: builder.rebuild(llm.conversation_history)
    state = LocalStateService(llm, None)
    result = await state.resume_conversation(log.session_id)
    assert llm.conversation_history[0].role == "system"
    assert llm.conversation_history[0].content == "current instructions with enabled skill"
    assert llm.conversation_history[0].metadata["system_initialization"] is True
    assert all(item["content"] != "old instructions" for item in result["messages"])
    assert log.session_file.read_text() == saved

    plugin = ContextCompactionPlugin.__new__(ContextCompactionPlugin)
    plugin.event_bus = None
    plugin._get_conversation_history = MagicMock(return_value=llm.conversation_history)
    plugin._keep_recent_count = MagicMock(return_value=2)
    plugin._get_live_task_ids = MagicMock(return_value=set())
    plugin._get_current_session_id = MagicMock(return_value="chat")
    plugin._apply_pending_compaction = AsyncMock()
    plugin._log_compaction_event = AsyncMock()
    plugin._effective_prompt_tokens = MagicMock(return_value=0)
    plugin._compaction_round = 0
    plugin._last_summarization_model = None
    await plugin._rollover_with_summary({}, None, boundary="turn")
    assert plugin._pending_compaction[0].content == "current instructions with enabled skill"


@pytest.mark.asyncio
async def test_display_loaders_keep_prompt_hidden_and_rebuild_it():
    records = [{"role": "user", "content": "old instructions", "metadata": {"system_initialization": True}},
               {"role": "user", "content": "hello"}]
    plugin = ResumeConversationPlugin(event_bus=Mock(), config={})
    plugin.conversation_manager = SimpleNamespace(messages=records)
    llm = SimpleNamespace(conversation_history=[], session_stats={})
    llm.rebuild_system_prompt = Mock(side_effect=lambda: setattr(llm.conversation_history[0], "content", "fresh"))
    plugin.llm_service = llm
    shown = plugin._prepare_session_display("header", "done")
    assert llm.conversation_history[0].role == "system"
    assert llm.conversation_history[0].content == "fresh"
    assert all(content != "old instructions" for _, content, _ in shown)
    plugin.event_bus = SimpleNamespace(emit_with_hooks=AsyncMock())
    await plugin._load_and_display_session("header", "done")
    assert llm.conversation_history[0].role == "system"
    assert llm.conversation_history[0].content == "fresh"
    shown = plugin.event_bus.emit_with_hooks.call_args.args[1]["messages"]
    assert all(item["content"] != "old instructions" for item in shown)
