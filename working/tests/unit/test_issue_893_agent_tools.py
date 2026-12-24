"""Agent tool scopes distinguish missing, empty, and invalid metadata (#893)."""

import logging
from types import SimpleNamespace

import pytest

from kollabor_agent.agent_manager import Agent
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.runtime import AgentRuntime, get_agent_tool_scope


def make_agent(tmp_path, metadata):
    directory = tmp_path / "agent"
    directory.mkdir()
    (directory / "system_prompt.md").write_text("test", encoding="utf-8")
    if metadata is not None:
        (directory / "agent.json").write_text(metadata, encoding="utf-8")
    return directory


@pytest.mark.parametrize("metadata,scope", [(None, None), ("{}", None), ('{"tools": []}', []),
                                            ('{"tools": ["file-read"]}', ["file-read"]),
                                            ('{"tools": ["*"]}', None)])
def test_scope_survives_loading_and_runtime(tmp_path, metadata, scope):
    agent = Agent.from_directory(make_agent(tmp_path, metadata))
    assert agent is not None
    assert get_agent_tool_scope(agent) == scope
    runtime = AgentRuntime.from_agent(agent)
    assert get_agent_tool_scope(runtime) == scope
    integration = object.__new__(MCPIntegration)
    integration._agent_manager = SimpleNamespace(get_active_agent=lambda: runtime)
    assert integration._get_bundle_tool_list() == scope


@pytest.mark.parametrize("metadata", ['{"tools": [', '[]', '{"tools": "file-read"}',
                                      '{"tools": null}', '{"tools": [1]}'])
def test_invalid_metadata_fails_to_load_with_error(tmp_path, caplog, metadata):
    directory = make_agent(tmp_path, metadata)
    with caplog.at_level(logging.ERROR):
        assert Agent.from_directory(directory) is None
    assert "agent.json" in caplog.text
    assert "agent" in caplog.text
