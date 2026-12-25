import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions


@pytest.mark.asyncio
async def test_failed_connect_returns_reason(monkeypatch):
    async def enable(*_args, **_kwargs):
        pass

    async def reload():
        return {"failed_servers": ["memory"], "failure_reasons": {"memory": "Executable not found"}}

    async def snapshot(_session):
        return object()

    state = SimpleNamespace(enable_mcp_server=enable, reload_mcp_servers=reload)
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s": session})
    monkeypatch.setattr(sessions, "_mcp_snapshot", snapshot)
    monkeypatch.setattr(
        sessions, "_find_server", lambda *_: SimpleNamespace(connected=False, tool_count=0, tools=[])
    )
    result = await sessions.connect_server("s", "memory")
    assert result["status"] == "enabled"
    assert result["reason"] == "Executable not found"


@pytest.mark.asyncio
async def test_missing_executable_reports_reason(tmp_path):
    from kollabor_agent.mcp_integration import MCPServerConnection

    connection = MCPServerConnection("memory", "kollab-nonexistent-executable-3374", cwd=tmp_path)
    assert not await connection.connect()
    assert "not found" in connection.error.lower()
