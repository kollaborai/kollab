"""Per-run CLI tool scopes are honored by pipe-mode tool access."""

from types import SimpleNamespace

import pytest

from kollabor.cli import parse_arguments
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.tool_executor import ToolExecutor


def test_pipe_tools_flag_parses_comma_separated_registry_names():
    args = parse_arguments(
        plugin_classes=[],
        argv=["-p", "--tools", "file-read,file-edit", "review this"],
    )

    assert args.tools == ["file-read", "file-edit"]


def test_help_documents_pipe_tool_allowlist():
    args = parse_arguments(plugin_classes=[], argv=[])

    help_text = args._parser.format_help()
    assert "--tools NAMES" in help_text
    assert "narrows the active agent's tool list" in help_text


def test_unknown_tool_name_fails_during_argument_parsing(capsys):
    with pytest.raises(SystemExit) as error:
        parse_arguments(plugin_classes=[], argv=["-p", "--tools", "not-a-tool", "review"])

    assert error.value.code != 0
    assert "Unknown tool" in capsys.readouterr().err


def test_run_scope_refuses_bundle_tools_outside_cli_allowlist():
    executor = ToolExecutor(mcp_integration=None, event_bus=None)
    executor.set_bundle_scope(["file-read", "file-edit"])
    executor.set_run_tool_scope(["file-read"])

    assert executor._check_bundle_scope("file_read") is None
    denial = executor._check_bundle_scope("file_edit")
    assert denial is not None
    assert "file-edit" in denial


def test_run_scope_filters_native_tools_and_cannot_widen_bundle():
    agent = SimpleNamespace(tools=["file-read", "file-edit"])
    integration = MCPIntegration(agent_manager=SimpleNamespace(get_active_agent=lambda: agent))
    integration.set_run_tool_scope(["file-read"])

    assert integration._get_bundle_tool_list() == ["file-read"]
    names = {tool["name"] for tool in integration._get_registry_tools() or []}
    assert "file_read" in names
    assert "file_edit" not in names

    restricted_agent = SimpleNamespace(tools=["file-read"])
    restricted = MCPIntegration(
        agent_manager=SimpleNamespace(get_active_agent=lambda: restricted_agent)
    )
    restricted.set_run_tool_scope(["file-read", "file-edit"])
    assert restricted._get_bundle_tool_list() == ["file-read"]
