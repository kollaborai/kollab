"""Connecting an MCP server that does not start answers why (#3374)."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.snapshots import McpServerInfo, McpSnapshot


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("summary", "connected", "status", "error"),
    [
        ({"failed_reasons": {"memory": "This computer is missing npx or a program that it needs."}}, False, "enabled",
         "This computer is missing npx or a program that it needs."),
        ({}, False, "enabled", ""),  # an agent that does not say
        (None, False, "enabled", ""),
        ({"failed_reasons": {"other": "It gave no answer when it started."}}, True, "connected", ""),
    ],
)
async def test_the_answer_carries_the_reason(monkeypatch, summary, connected, status, error):
    class State:
        connected = False

        async def get_mcp_state(self):
            server = McpServerInfo(name="memory", enabled=True, connected=self.connected)
            return McpSnapshot(total_servers=1, servers=[server])

        async def enable_mcp_server(self, name, *, persist=True):
            assert persist is False

        async def reload_mcp_servers(self):
            self.connected = connected
            return summary

    session = SimpleNamespace(session_id="s1", state=State(), _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    answer = await sessions.connect_server("s1", "memory")

    assert (answer["status"], answer["error"]) == (status, error)


@pytest.mark.asyncio
@pytest.mark.parametrize("known", [True, False])
async def test_the_agent_decides_whether_a_server_exists(monkeypatch, known):
    """Its list holds the servers of this chat only, so one missing there can still be connected."""

    class State:
        servers = []

        async def get_mcp_state(self):
            return McpSnapshot(total_servers=len(self.servers), servers=self.servers)

        async def enable_mcp_server(self, name, *, persist=True):
            if not known:
                raise ValueError(f"MCP server {name!r} is not configured")
            self.servers = [McpServerInfo(name=name, enabled=True)]

        async def reload_mcp_servers(self):
            return {"failed_reasons": {"notes": "It stopped while it was starting (exit code 3)."}}

    session = SimpleNamespace(session_id="s1", state=State(), _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    if not known:
        with pytest.raises(sessions.HTTPException) as refused:
            await sessions.connect_server("s1", "notes")
        assert refused.value.status_code == 404
        return
    answer = await sessions.connect_server("s1", "notes")
    assert (answer["status"], answer["error"]) == ("enabled", "It stopped while it was starting (exit code 3).")
