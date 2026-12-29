"""A new chat drops tools granted only in the previous chat."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_new_chat_revokes_granted_tools_and_keeps_agent_tools():
    config = MagicMock()
    config.get.side_effect = lambda _key, default=None: default
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    bus.get_service.return_value = None
    llm = LLMService(config=config, event_bus=bus, renderer=MagicMock())
    agent = SimpleNamespace(name="coder", tools=["file-read"])
    llm.agent_manager = SimpleNamespace(get_active_agent=lambda: agent)
    llm.tool_executor.set_bundle_scope(["file-read"])
    await llm.inject_tool_grant("terminal", reason="chat grant")
    assert set(llm.tool_executor._bundle_tools) == {"file-read", "terminal"}

    state = LocalStateService(llm, None)
    await state.restart_session()
    assert set(llm.tool_executor._bundle_tools) == {"file-read"}
    await state.restart_session()
    assert set(llm.tool_executor._bundle_tools) == {"file-read"}
