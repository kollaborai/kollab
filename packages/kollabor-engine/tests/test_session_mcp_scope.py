import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions
from kollabor_engine.session import EngineSession

from kollabor.state import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_session_requested_mcp_server_does_not_change_saved_settings(
    tmp_path, monkeypatch
):
    from kollabor_agent import MCPManager

    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config(
        {"servers": {"memory": {"command": "memory-server", "enabled": False}}}
    )

    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {"memory": {"command": "memory-server", "enabled": False}}
    integration.session_servers = {}
    integration.tool_registry = {}
    integration.server_connections = {}
    integration._active_connections = set()
    integration._cancel_requested = False
    integration.event_bus = None
    integration.session_id = "session-mcp-scope"
    integration.user_token = None
    integration._agent_manager = None
    integration.workspace = tmp_path
    integration.shutdown = _noop
    integration._load_mcp_config = lambda: integration.mcp_servers.update(
        manager.load_config()["servers"]
    )
    discovered_servers = []

    async def connect(name):
        discovered_servers.append(name)
        integration.server_connections[name] = SimpleNamespace(initialized=True)

    integration.connect_mcp_server = connect
    integration._refresh_native_tools_after_reload = _noop
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    state._mcp_manager = lambda: manager

    session = EngineSession.__new__(EngineSession)
    session.session_id = "session-mcp-scope"
    session.daemon = SimpleNamespace(state=state)
    session.mcp_server_names = ["memory"]

    await session._apply_mcp_servers()

    assert manager.load_config()["servers"]["memory"]["enabled"] is False
    assert integration.session_servers["memory"]["enabled"] is True
    assert discovered_servers == ["memory"]


@pytest.mark.asyncio
async def test_session_connect_keeps_saved_disabled_server_disabled(tmp_path, monkeypatch):
    from kollabor_agent import MCPManager

    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.save_config(
        {"servers": {"memory": {"command": "memory-server", "enabled": False}}}
    )
    lock = asyncio.Lock()
    integration = SimpleNamespace(
        mcp_servers={"memory": {"command": "memory-server", "enabled": False}},
        session_servers={},
        connect_mcp_server=_noop,
        _mcp_reload_lock=lambda: lock,
    )
    state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
    state._mcp_manager = lambda: manager
    session = SimpleNamespace(
        state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[]
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s": session})
    monkeypatch.setattr(sessions, "_mcp_snapshot", _snapshot)
    monkeypatch.setattr(
        sessions,
        "_find_server",
        lambda *_: SimpleNamespace(connected=False, tool_count=0, tools=[]),
    )

    await sessions.connect_server("s", "memory")

    assert manager.load_config()["servers"]["memory"]["enabled"] is False


@pytest.mark.asyncio
async def test_session_does_not_report_disconnected_server_as_attached():
    async def connect(name):
        return SimpleNamespace(servers=[SimpleNamespace(name=name, connected=False)])

    session = EngineSession.__new__(EngineSession)
    session.session_id = "disconnected"
    session.daemon = SimpleNamespace(state=SimpleNamespace(connect_mcp_server=connect))
    session.mcp_server_names = ["offline"]

    with pytest.raises(RuntimeError, match="did not connect"):
        await session._apply_mcp_servers()


@pytest.mark.asyncio
async def test_configured_server_error_is_not_treated_as_missing():
    async def connect(_name):
        raise ValueError("invalid connection")

    async def test_server(_name):
        return {"found": True}

    session = EngineSession.__new__(EngineSession)
    session.session_id = "invalid"
    session.daemon = SimpleNamespace(
        state=SimpleNamespace(connect_mcp_server=connect, test_mcp_server=test_server)
    )
    session.mcp_server_names = ["broken"]

    with pytest.raises(ValueError, match="invalid connection"):
        await session._apply_mcp_servers()


async def _snapshot(_session):
    return object()


async def _noop(*_args, **_kwargs):
    return None
