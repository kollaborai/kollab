"""A response from a replaced engine session cannot reach its successor."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions


@pytest.mark.asyncio
async def test_engine_rejects_primitive_result_after_session_replacement(monkeypatch):
    started, finish = asyncio.Event(), asyncio.Event()

    async def access(_name, _action, _inputs):
        started.set()
        await finish.wait()
        return {"contents": [{"text": "old session"}]}

    registry = {"session": SimpleNamespace(state=SimpleNamespace(access_mcp_primitive=access))}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    body = sessions.McpPrimitiveRequest(action="read_resource", inputs={"uri": "docs://guide"})
    task = asyncio.create_task(sessions.access_mcp_primitive("session", "one", body))
    await asyncio.wait_for(started.wait(), 30)
    registry["session"] = SimpleNamespace(state=SimpleNamespace())
    finish.set()
    with pytest.raises(HTTPException) as exc:
        await asyncio.wait_for(task, 30)
    assert exc.value.status_code == 409
