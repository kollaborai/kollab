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
        ({"failed_reasons": {"memory": "Node.js is not installed on this computer."}}, False, "enabled",
         "Node.js is not installed on this computer."),
        ({}, False, "enabled", ""),  # an agent that does not say
        (None, False, "enabled", ""),
        ({"failed_reasons": {"other": "It did not answer within 15 seconds."}}, True, "connected", ""),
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
