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
@pytest.mark.parametrize("exc", [RuntimeError("daemon exited"), ValueError("hub identity in use"), TimeoutError("slow")])
async def test_a_generic_failure_with_a_chosen_pick_is_not_marked(engine, monkeypatch, exc):
    """Only a refusal the engine can name is a pick refusal: a daemon crash with a model chosen is not."""
    failing(monkeypatch, exc)
    resp = await start(engine, model="m1", effort="high")
    assert resp.status_code in (409, 503) and "pick_refused" not in resp.json()
    assert server.get_session_registry() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model", "effort", "why"),
    [("gpt-4.1", "", "retired"), ("claude-haiku-4-5", "high", "takes no")],
)
async def test_a_pick_the_engine_names_unlaunchable_is_marked_before_any_daemon(engine, model, effort, why):
    resp = await start(engine, profile="oai", model=model, effort=effort)
    assert resp.status_code == 409
    assert resp.json()["pick_refused"] is True and why in resp.json()["detail"]
    assert engine.spawned == [] and server.get_session_registry() == {}


@pytest.mark.asyncio
async def test_after_a_true_refusal_one_start_on_the_profiles_own_gives_the_agent(engine):
    refused = await start(engine, profile="oai", model="gpt-4.1")
    assert refused.json()["pick_refused"] is True
    plain = await start(engine, profile="oai")  # what the client sends once, without the pick
    assert plain.status_code == 200
    assert engine.spawned == [{"profile": "oai"}] and len(server.get_session_registry()) == 1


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
