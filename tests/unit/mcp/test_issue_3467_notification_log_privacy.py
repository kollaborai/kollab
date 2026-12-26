"""MCP notification failures do not write server names or exceptions to logs."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


def test_connection_notification_failure_does_not_log_private_values(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)

    def fail(*_args, **_kwargs):
        raise RuntimeError('private-exception-marker')

    monkeypatch.setattr('kollabor_ai.notifications.producer.push_env', fail)
    integration._push_env_mcp_connect('private-server-marker', 1)
    assert 'private-server-marker' not in caplog.text
    assert 'private-exception-marker' not in caplog.text
    assert 'notification' in caplog.text


@pytest.mark.asyncio
async def test_grant_notification_failure_does_not_log_server_name(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    service = SimpleNamespace(
        _first_turn_complete=True,
        config={},
        inject_mcp_tool_grants=AsyncMock(side_effect=RuntimeError('private-exception-marker')),
    )
    bus = SimpleNamespace(get_service=lambda _name: service)
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    await integration._auto_grant_mcp_tools('private-server-marker', [{'name': 'probe'}])
    assert 'private-server-marker' not in caplog.text
    assert 'private-exception-marker' not in caplog.text
    assert 'grant' in caplog.text


@pytest.mark.asyncio
async def test_fallback_grant_failure_does_not_log_private_values(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    service = SimpleNamespace(
        _first_turn_complete=True,
        config={},
        inject_tool_grant=AsyncMock(side_effect=RuntimeError('private-exception-marker')),
    )
    bus = SimpleNamespace(get_service=lambda _name: service)
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    with caplog.at_level('DEBUG', logger='kollabor_agent.mcp_integration'):
        await integration._auto_grant_mcp_tools('private-server-marker', [{'name': 'private-tool-marker'}])
    assert 'private-tool-marker' not in caplog.text
    assert 'private-exception-marker' not in caplog.text
