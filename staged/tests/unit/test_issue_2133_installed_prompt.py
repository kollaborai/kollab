"""Regression tests for installing rebuilt prompts on a running daemon (#2133)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.state import LocalStateService
from kollabor_ai.system_prompt_builder import SystemPromptBuilder
from kollabor_events.data_models import ConversationMessage


class _Config:
    def get(self, key, default=None):
        if key == "kollabor.tool_registry.use_registry":
            return False
        if key == "kollabor.llm.lazy_mcp_tools":
            return False
        return default


def _daemon(*, agent_manager=None):
    config = _Config()
    builder = SystemPromptBuilder(
        config=config,
        agent_manager=agent_manager,
        util_imports={
            "render_system_prompt": lambda prompt, **kwargs: prompt,
            "initialize_system_prompt": lambda: None,
            "get_system_prompt_content": lambda: "launch agent prompt",
            "get_system_prompt_path": lambda: Path("/tmp/system_prompt.md"),
        },
    )
    llm = object.__new__(LLMService)
    llm._prompt_builder = builder
    llm.conversation_history = [
        ConversationMessage(
            role="system",
            content="launch agent prompt",
            metadata={"system_initialization": True},
        )
    ]
    return llm, builder


@pytest.mark.asyncio
async def test_installed_prompt_survives_rebuild_and_finalizes_once():
    agent = SimpleNamespace(
        name="writer",
        directory=Path("/tmp/writer"),
        type_snapshot_loaded=False,
        system_prompt="launch agent prompt",
    )
    manager = SimpleNamespace(
        event_bus=None,
        active_agent_name="writer",
        get_active_agent=lambda: agent,
        get_system_prompt=lambda **kwargs: "launch agent prompt",
    )
    llm, builder = _daemon(agent_manager=manager)
    plugin = MagicMock()
    plugin.get_system_prompt_addition.return_value = "plugin addition"
    builder.set_plugin_instances({"test": plugin})
    builder._get_registry_tool_reference = lambda: "tool reference"
    builder._get_mcp_tool_summaries = lambda: "MCP summaries"
    state = LocalStateService(llm_service=llm, profile_manager=MagicMock())

    snapshot = await state.set_system_prompt("rebuilt engine prompt", source="engine")

    assert snapshot.content == "rebuilt engine prompt"
    assert (await state.get_system_prompt()).content.startswith("rebuilt engine prompt")
    assert llm.conversation_history[0].content.count("plugin addition") == 1
    assert llm.conversation_history[0].content.count("tool reference") == 1
    assert llm.conversation_history[0].content.count("MCP summaries") == 1

    assert llm.rebuild_system_prompt() is True
    current = (await state.get_system_prompt()).content
    assert current.startswith("rebuilt engine prompt")
    assert current.count("plugin addition") == 1
    assert current.count("tool reference") == 1
    assert current.count("MCP summaries") == 1


@pytest.mark.asyncio
async def test_switching_agent_clears_installed_prompt():
    old_agent = SimpleNamespace(
        name="old",
        description="",
        profile="",
        source="",
        default_skills=[],
        active_skills=[],
        skills={},
        system_prompt="old prompt",
        directory=Path("/tmp/old"),
    )
    new_agent = SimpleNamespace(
        name="new",
        description="",
        profile="",
        source="",
        default_skills=[],
        active_skills=[],
        skills={},
        system_prompt="new agent prompt",
        directory=Path("/tmp/new"),
    )
    manager = MagicMock()
    manager.get_active_agent.return_value = old_agent

    def switch_agent(name):
        manager.active_agent_name = name
        manager.get_active_agent.return_value = new_agent
        return True

    manager.set_active_agent.side_effect = switch_agent
    manager.get_agent_names.return_value = ["old", "new"]
    manager.get_system_prompt.return_value = "new agent prompt"
    llm, _builder = _daemon(agent_manager=manager)
    state = LocalStateService(
        llm_service=llm, profile_manager=MagicMock(), agent_manager=manager
    )
    await state.set_system_prompt("installed prompt", source="engine")

    await state.set_agent("new")

    assert "new agent prompt" in (await state.get_system_prompt()).content
    assert "installed prompt" not in (await state.get_system_prompt()).content
