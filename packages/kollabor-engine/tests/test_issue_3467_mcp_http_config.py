"""Remote MCP definitions and secret preservation at the engine boundary."""

import json

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import mcp


@pytest.fixture
def isolated_config(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp_settings.json")
    return tmp_path / "mcp_settings.json"


@pytest.mark.asyncio
async def test_http_definition_round_trips_without_exposing_secret(isolated_config):
    created = await mcp.add_server(
        mcp.AddServerRequest(
            name="remote",
            type="http",
            url="https://example.com/mcp",
            env={"API_KEY": "private-value"},
        )
    )
    assert created["config"]["env"]["API_KEY"] != "private-value"
    listed = await mcp.list_servers()
    assert listed["servers"]["remote"]["url"] == "https://example.com/mcp"
    assert "private-value" not in json.dumps(listed)
    await mcp.update_server(
        "remote",
        mcp.UpdateServerRequest(
            type="http",
            url="https://example.com/mcp",
            env=listed["servers"]["remote"]["env"],
        ),
    )
    assert (
        json.loads(isolated_config.read_text())["servers"]["remote"]["env"]["API_KEY"]
        == "private-value"
    )


@pytest.mark.asyncio
async def test_http_definition_rejects_embedded_credentials(isolated_config):
    with pytest.raises(HTTPException) as exc:
        await mcp.add_server(
            mcp.AddServerRequest(
                name="remote",
                type="http",
                url="https://user:secret@example.com/mcp",
            )
        )
    assert exc.value.status_code == 400
    assert not isolated_config.exists()


@pytest.mark.asyncio
async def test_session_can_connect_server_added_after_agent_started(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from kollabor_engine.routes import sessions

    from kollabor.state.local import LocalStateService

    integration = SimpleNamespace(mcp_servers={}, session_servers={})
    integration._load_mcp_config = lambda: integration.mcp_servers.update(
        {
            "new": {"type": "http", "url": "https://example.com/mcp", "enabled": False},
        }
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    connected = False

    async def reload_servers():
        nonlocal connected
        connected = True

    async def snapshot(_session):
        entries = [
            SimpleNamespace(name=name, connected=connected, tool_count=0, tools=[])
            for name in integration.session_servers
        ]
        return SimpleNamespace(servers=entries)

    state.reload_mcp_servers = reload_servers
    session = SimpleNamespace(
        state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[]
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": session})
    monkeypatch.setattr(sessions, "_mcp_snapshot", snapshot)
    result = await sessions.connect_server("session", "new")
    assert result["status"] == "connected"
    assert integration.session_servers["new"]["enabled"] is True


@pytest.mark.asyncio
async def test_authorization_start_is_restricted_to_local_agent_and_phone_is_denied(
    monkeypatch,
):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from kollabor_engine.routes import sessions

    begin = AsyncMock(
        return_value={"status": "authorization_required", "attempt_id": "attempt-id"}
    )
    session = SimpleNamespace(
        state=SimpleNamespace(begin_mcp_authorization=begin),
        _mcp_lock=asyncio.Lock(),
        device=None,
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": session})
    with pytest.raises(HTTPException) as exc:
        await sessions.begin_mcp_authorization(
            "session",
            "server",
            SimpleNamespace(headers={"x-kollab-plugin-remote": "1"}),
        )
    assert exc.value.status_code == 403
    session.device = "remote-device"
    with pytest.raises(HTTPException) as exc:
        await sessions.begin_mcp_authorization(
            "session", "server", SimpleNamespace(headers={})
        )
    assert exc.value.status_code == 403
    begin.assert_not_awaited()
    session.device = None
    response = await sessions.begin_mcp_authorization(
        "session", "server", SimpleNamespace(headers={})
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    begin.assert_awaited_once_with("server")
