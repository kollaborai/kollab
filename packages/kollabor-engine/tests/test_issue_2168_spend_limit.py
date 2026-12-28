"""The engine shows an agent's spend limit and lets a window change it (#2168)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from kollabor_engine import session as session_module
from kollabor_engine.routes import permissions
from kollabor_engine.session import EngineSession

FIVE = {"limit_usd": 5, "used_usd": 1.2, "price_known": True, "paused": False}


def make_session(provider="openai", state=None):
    session = EngineSession("s-2168", SimpleNamespace(name="work", provider=provider, model="gpt-4o"))
    session.daemon = SimpleNamespace(
        alive=True, state=state or SimpleNamespace(), identity="lapis", agent_name="", pid=1, startup_error="",
    )
    return session


@pytest_asyncio.fixture
async def window(monkeypatch):
    session = make_session(state=SimpleNamespace(set_spend_limit=AsyncMock(return_value=FIVE)))
    monkeypatch.setattr(permissions, "get_session_registry", lambda: {session.session_id: session})
    app = FastAPI()
    app.include_router(permissions.router)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        def put(body, name="s-2168"):
            return client.put(f"/sessions/{name}/spend-limit", json=body)

        yield SimpleNamespace(put=put, session=session)


@pytest.mark.asyncio
async def test_a_window_sets_the_limit(window):
    answer = await window.put({"limit_usd": 5})
    assert (answer.status_code, answer.json()) == (200, FIVE)
    window.session.state.set_spend_limit.assert_awaited_once_with(5)
    assert window.session.to_dict()["spend_limit"] == FIVE

    assert (await window.put({"limit_usd": None})).status_code == 200
    window.session.state.set_spend_limit.assert_awaited_with(None)


@pytest.mark.asyncio
async def test_wrong_values_never_reach_the_agent(window):
    for body in ({"limit_usd": True}, {"limit_usd": 5.5}, {"limit_usd": 5.0}, {"limit_usd": "5"}, {"limit_usd": 0},
                 {"limit_usd": 1001}, {"limit_usd": -1}, {}):
        assert (await window.put(body)).status_code == 400, body
    assert (await window.put({"limit_usd": 5}, "nobody")).status_code == 404
    window.session.state.set_spend_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_an_agent_that_refuses_says_why(window):
    window.session.state.set_spend_limit.side_effect = ValueError("this agent has no name yet")
    answer = await window.put({"limit_usd": 5})
    assert (answer.status_code, answer.json()["detail"]) == (409, "this agent has no name yet")
    assert window.session.to_dict()["spend_limit"] is None


@pytest.mark.asyncio
async def test_a_session_reads_it_when_it_connects(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    daemon = make_session(state=SimpleNamespace(
        set_approval_mode=AsyncMock(), get_spend_limit=AsyncMock(return_value=FIVE),
    )).daemon
    monkeypatch.setattr(session_module, "get_daemon_pool", lambda: SimpleNamespace(
        spawn=AsyncMock(return_value=daemon), stop=AsyncMock(),
    ))
    session = make_session()
    session.daemon, session.refresh_history = None, AsyncMock()
    try:
        await session.initialize()
    finally:
        if session._event_task is not None:
            session._event_task.cancel()
    assert session.to_dict()["spend_limit"] == FIVE


@pytest.mark.asyncio
async def test_an_adopted_agent_is_asked_too_and_an_older_one_has_no_limit():
    facts = dict(
        get_active_profile=AsyncMock(return_value=SimpleNamespace(name="work", provider="openai", model="gpt-4o")),
        get_permission_state=AsyncMock(return_value=SimpleNamespace(approval_mode="DEFAULT")),
    )
    session = make_session(state=SimpleNamespace(**facts, get_spend_limit=AsyncMock(return_value=FIVE)))
    await session._read_agent_facts()
    assert session.to_dict()["spend_limit"] == FIVE

    older = make_session(state=SimpleNamespace(
        **facts, get_spend_limit=AsyncMock(side_effect=RuntimeError("Method not found")),
    ))
    await older._read_agent_facts()
    assert older.to_dict()["spend_limit"] is None


@pytest.mark.asyncio
async def test_it_follows_the_agent_and_is_not_shown_for_a_harness():
    session = make_session()
    paused = {**FIVE, "used_usd": 5.1, "paused": True}
    events = [{"type": "spend_limit", "state": paused}, {"type": "daemon_closed"}]
    queue = SimpleNamespace(get=AsyncMock(side_effect=events))
    session.subscribe, session.unsubscribe = lambda *_a, **_k: queue, lambda _queue: None
    await session._track_events()
    assert session.to_dict()["spend_limit"] == paused

    session.profile = SimpleNamespace(name="claude", provider="acp", model="opus", description="Claude Code")
    assert session.to_dict()["spend_limit"] is None
