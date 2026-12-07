"""A create that fails because its chosen pick could not launch says so in a structured field (#2312), so the
client retries on the profile's own only for that, never for an unrelated or ambiguous failure."""

# ruff: noqa: F811  (the engine fixture is imported, then named as a test argument)
import pytest
from kollabor_engine import server  # type: ignore[import-not-found]
from kollabor_engine.session import EngineSession  # type: ignore[import-not-found]
from test_issue_2312_agent_model_persistence import FakeState, engine, start  # noqa: F401  (the fixture and helper)


def failing(monkeypatch, exc):
    async def boom(self, on_spawned=None, **_):
        raise exc

    monkeypatch.setattr(EngineSession, "initialize", boom)


@pytest.mark.asyncio
@pytest.mark.parametrize("exc", [RuntimeError("daemon exited"), ValueError("model takes no effort")])
async def test_a_launch_that_fails_on_a_chosen_pick_is_marked_and_leaves_no_session(engine, monkeypatch, exc):
    failing(monkeypatch, exc)
    resp = await start(engine, model="m1", effort="high")
    assert resp.status_code in (409, 503)
    assert resp.json()["pick_refused"] is True and resp.json()["detail"]
    assert server.get_session_registry() == {}  # nothing is left running to duplicate


@pytest.mark.asyncio
async def test_a_launch_that_fails_with_no_pick_is_not_marked(engine, monkeypatch):
    failing(monkeypatch, RuntimeError("daemon exited"))
    resp = await start(engine)
    assert resp.status_code == 503 and "pick_refused" not in resp.json()


@pytest.mark.asyncio
async def test_a_failed_saved_pick_restore_is_not_marked(engine, monkeypatch):
    first = (await start(engine, model="m1", effort="high", remember=True)).json()
    server.get_session_registry().clear()
    failing(monkeypatch, RuntimeError("daemon exited"))
    resp = await start(engine, restore_pick=True)
    assert resp.status_code == 503 and "pick_refused" not in resp.json()
    assert first["session_id"]


@pytest.mark.asyncio
async def test_a_default_the_daemon_ignored_is_not_called_a_chosen_pick(engine):
    FakeState.panel_ok = False  # the fake harness keeps its own default
    # a folder default or Learn launch rides the create request but is not kept: remember is not sent
    body = (await start(engine, profile="harness", model="opus-x", effort="max")).json()
    assert "instead of the requested pick" in body["pick_restore"]["error"]
    assert "chosen" not in body["pick_restore"]["error"]
