"""Resource and prompt access remains scoped to the selected session/server."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService


@pytest.mark.asyncio
async def test_resource_access_crosses_rpc_and_selected_session(monkeypatch):
    class Bridge:
        def __init__(self):
            self.handlers = {}

        def register(self, name, handler):
            self.handlers[name] = handler

        async def call(self, name, params, timeout=None):
            return await self.handlers[name](params)

    first = SimpleNamespace(
        initialized=True,
        capabilities=["resources"],
        read_resource=AsyncMock(return_value={"contents": [{"text": "first"}]}),
    )
    second = SimpleNamespace(
        initialized=True,
        capabilities=["resources"],
        read_resource=AsyncMock(return_value={"contents": [{"text": "second"}]}),
    )
    local = LocalStateService(
        SimpleNamespace(mcp_integration=SimpleNamespace(server_connections={"one": first, "two": second})), None
    )
    bridge = Bridge()
    register_state_handlers(bridge, local)
    remote = RemoteStateService(bridge)
    registry = {"selected": SimpleNamespace(state=remote)}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    response = await sessions.access_mcp_primitive(
        "selected",
        "two",
        sessions.McpPrimitiveRequest(action="read_resource", inputs={"uri": "file:///report"}),
    )
    assert b'"second"' in response.body
    assert response.headers["cache-control"] == "no-store"
    first.read_resource.assert_not_awaited()
    second.read_resource.assert_awaited_once_with("file:///report")
    with pytest.raises(HTTPException) as exc:
        await sessions.access_mcp_primitive("missing", "two", sessions.McpPrimitiveRequest(action="list_resources"))
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_access_rejects_unsupported_operations_bad_input_and_large_output():
    connection = SimpleNamespace(
        initialized=True,
        capabilities=["resources"],
        read_resource=AsyncMock(return_value={"contents": [{"text": "x" * 1_000_001}]}),
    )
    state = LocalStateService(
        SimpleNamespace(mcp_integration=SimpleNamespace(server_connections={"one": connection})), None
    )
    with pytest.raises(ValueError, match="Unsupported"):
        await state.access_mcp_primitive("one", "close", {})
    with pytest.raises(ValueError, match="Invalid resource"):
        await state.access_mcp_primitive("one", "read_resource", {"uri": ""})
    with pytest.raises(ValueError, match="unavailable"):
        await state.access_mcp_primitive("one", "list_prompts", {})
    with pytest.raises(ValueError, match="display limit"):
        await state.access_mcp_primitive("one", "read_resource", {"uri": "file:///report"})
    connection.initialized = False
    with pytest.raises(ValueError, match="not connected"):
        await state.access_mcp_primitive("one", "read_resource", {"uri": "file:///report"})
