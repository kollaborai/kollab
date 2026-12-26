"""Connecting an MCP server that does not start answers why (#3374)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import sessions

from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor.state.snapshots import McpServerInfo, McpSnapshot
from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_rpc import RpcTimeoutError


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

        async def connect_mcp_server(self, name):
            self.connected = connected

        async def get_mcp_server_details(self):
            return {"memory": {"connected": self.connected, "tool_ids": [],
                               "start_error": (summary or {}).get("failed_reasons", {}).get("memory", "")}}

    session = SimpleNamespace(session_id="s1", state=State(), _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    answer = await sessions.connect_server("s1", "memory")

    assert (answer["status"], answer["error"]) == (status, error)


@pytest.mark.asyncio
async def test_an_agent_with_mcp_switched_off_names_the_switch(monkeypatch):
    """It starts no server then, so no server has a reason of its own."""
    lock = asyncio.Lock()
    integration = SimpleNamespace(
        mcp_servers={"memory": {}}, session_servers={}, shutdown=AsyncMock(), _mcp_reload_lock=lambda: lock,
    )
    agent = SimpleNamespace(mcp_integration=integration, config={"plugins.mcp.enabled": False})
    state = LocalStateService(llm_service=agent, profile_manager=None)
    session = SimpleNamespace(session_id="s1", state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    answer = await sessions.connect_server("s1", "memory")

    assert answer["status"] == "enabled"
    assert answer["error"] == "MCP is switched off for this agent. Its switch is in Settings > Plugins > MCP."


@pytest.mark.asyncio
@pytest.mark.parametrize("known", [True, False])
async def test_the_agent_decides_whether_a_server_exists(monkeypatch, known):
    """Its list holds the servers of this chat only, so one missing there can still be connected."""

    class State:
        servers = []

        async def get_mcp_state(self):
            return McpSnapshot(total_servers=len(self.servers), servers=self.servers)

        async def connect_mcp_server(self, name):
            if not known:
                raise ValueError(f"MCP server {name!r} is not configured")
            self.servers = [McpServerInfo(name=name, enabled=True)]

        async def get_mcp_server_details(self):
            return {"notes": {"connected": False, "tool_ids": [],
                              "start_error": "It stopped while it was starting (exit code 3)."}}

    session = SimpleNamespace(session_id="s1", state=State(), _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    if not known:
        with pytest.raises(sessions.HTTPException) as refused:
            await sessions.connect_server("s1", "notes")
        assert refused.value.status_code == 404
        return
    answer = await sessions.connect_server("s1", "notes")
    assert (answer["status"], answer["error"]) == ("enabled", "It stopped while it was starting (exit code 3).")


@pytest.mark.asyncio
async def test_the_call_to_the_agent_waits_for_one_server_without_reloading_others(monkeypatch):
    """A single-server request has time for its startup and does not restart other servers."""
    silent = ["memory", "notes", "files"]
    methods = []

    class Agent:
        """The other end of the connection; it adds up the waits instead of waiting."""

        async def call(self, method, params, timeout):
            methods.append(method)
            if method == "state.connect_mcp_server":
                if timeout < 3 * MCPServerConnection.DEFAULT_STARTUP_TIMEOUT:
                    raise RpcTimeoutError(method)
            if method == "state.get_mcp_server_details":
                return {"servers": {"memory": {"connected": False, "tool_ids": [],
                                               "start_error": "It gave no answer when it started."}}}
            return McpSnapshot(servers=[McpServerInfo(name=name, enabled=True) for name in silent]).to_dict()

    state = RemoteStateService(Agent())
    session = SimpleNamespace(session_id="s1", state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[])
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"s1": session})

    answer = await sessions.connect_server("s1", "memory")

    assert (answer["status"], answer["error"]) == ("enabled", "It gave no answer when it started.")
    assert "state.connect_mcp_server" in methods and "state.reload_mcp_servers" not in methods
