"""Interactive requests use session-bound, no-store engine routes."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions


@pytest.mark.asyncio
async def test_engine_lists_and_answers_session_request_without_echo(monkeypatch):
    answers = []

    async def pending():
        return [{"id": "a" * 32, "server": "docs", "mode": "form", "message": "Name", "schema": {}}]

    async def answer(name, request_id, action, content):
        answers.append((name, request_id, action, content))
        return True

    registry = {"session": SimpleNamespace(state=SimpleNamespace(
        get_mcp_elicitations=pending, respond_mcp_elicitation=answer
    ))}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    listed = await sessions.get_mcp_elicitations("session")
    assert listed.headers["cache-control"] == "no-store"
    body = sessions.McpElicitationResponse(action="accept", content={"name": "Ada"})
    answered = await sessions.respond_mcp_elicitation("session", "docs", "a" * 32, body)
    assert answered.headers["cache-control"] == "no-store"
    assert b"Ada" not in answered.body
    assert answers == [("docs", "a" * 32, "accept", {"name": "Ada"})]


@pytest.mark.asyncio
async def test_engine_discards_interactions_after_session_replacement(monkeypatch):
    started, finish = asyncio.Event(), asyncio.Event()

    async def pending():
        started.set()
        await finish.wait()
        return [{"id": "a" * 32, "server": "docs"}]

    registry = {"session": SimpleNamespace(state=SimpleNamespace(get_mcp_elicitations=pending))}
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    task = asyncio.create_task(sessions.get_mcp_elicitations("session"))
    await asyncio.wait_for(started.wait(), 30)
    registry["session"] = SimpleNamespace(state=SimpleNamespace())
    finish.set()
    with pytest.raises(HTTPException) as exc:
        await asyncio.wait_for(task, 30)
    assert exc.value.status_code == 409
