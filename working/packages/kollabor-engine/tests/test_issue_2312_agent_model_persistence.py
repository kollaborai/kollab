"""A model and effort an agent was picked onto survive a restart and a sidebar Start (#2312).

Driven through the real routes (POST /sessions, POST /sessions/{id}/profile) with a fake daemon, so what is
pinned is the route behavior: the pick is recorded from the daemon's answer, Start puts it on the daemon's
command line before any turn, and a pick that cannot be honored stops the start with a reason."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from kollabor_engine import agent_models, daemon_pool, server  # type: ignore[import-not-found]
from kollabor_engine.auth import generate_token  # type: ignore[import-not-found]
from kollabor_engine.routes import sessions as sessions_routes  # type: ignore[import-not-found]
from kollabor_engine.session import EngineSession  # type: ignore[import-not-found]

PROFILES = {
    name: {"provider": "custom", "model": f"{name}-default", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-x"}
    for name in ("alpha", "beta")
}


PROFILES["oai"] = {"provider": "openai", "model": "gpt-5.6-luna", "api_key": "sk-x", "base_url": "http://127.0.0.1:9/v1"}
PROFILES["harness"] = {"provider": "acp", "command": ["/bin/true"]}
PROFILES["lvl"] = {**PROFILES["alpha"], "model": "lvl-default", "effort": "high"}  # a profile with its own effort


def write_config(home: Path, profiles: dict) -> None:
    (home / ".kollab").mkdir(exist_ok=True)
    (home / ".kollab" / "config.json").write_text(json.dumps({"kollabor": {"llm": {"profiles": profiles}}}))


class FakeState:
    """The daemon's side: what it runs, answering as the real one does."""

    def __init__(self, profile: str, model: str, effort: str = ""):
        self.profile, self.model, self.effort = profile, model, effort

    panel_calls: list = []
    panel_ok = True

    def snapshot(self):
        provider = PROFILES.get(self.profile, {}).get("provider", "custom")
        return SimpleNamespace(name=self.profile, model=self.model, effort=self.effort, provider=provider)

    async def panel_action(self, name, action, payload):
        FakeState.panel_calls.append((name, action, payload))
        if FakeState.panel_ok:
            self.model, self.effort = payload["model"] or self.model, payload["level"]
        return {"ok": FakeState.panel_ok, "message": None if FakeState.panel_ok else "harness refused the model"}

    async def get_active_profile(self):
        return self.snapshot()

    async def set_active_profile(self, name, model=None, effort=None, **_):
        if name not in PROFILES:
            raise ValueError(f"profile not found: {name!r}")
        self.profile = name
        self.model = model or PROFILES[name].get("model", "")
        self.effort = effort or ""
        if getattr(self, "silent_model", False):
            self.model = ""
        return self.snapshot()


@pytest_asyncio.fixture
async def engine(tmp_path, monkeypatch):
    write_config(tmp_path, PROFILES)
    FakeState.panel_calls, FakeState.panel_ok = [], True
    spawned = []

    async def fake_initialize(self, on_spawned=None, **_):
        # the daemon starts on the profile, then on the --model/--effort the engine put on its command line; a
        # harness cannot take flags and takes the pick from its environment instead, unless it refuses it
        harness_profile = self.profile.provider == "acp"
        harness = {"harness": True} if harness_profile else {}
        pick = self.launch_pick if self.launch_pick_profile in ("", self.profile.name) else {}
        spawned.append({"profile": self.profile.name, **pick, **harness})
        if harness_profile and not FakeState.panel_ok:
            pick = {}  # the harness refused the pick and runs its own default
        state = FakeState(
            self.profile.name,
            pick.get("model") or self.profile.model,
            pick.get("effort") or PROFILES.get(self.profile.name, {}).get("effort", ""),
        )
        self.daemon = SimpleNamespace(identity=self.requested_identity, state=state, alive=True, pid=1, socket_path="")

    monkeypatch.setattr(EngineSession, "initialize", fake_initialize)
    async def _no_persist(self):  # async on main since #2077; the restart path awaits it
        return None

    monkeypatch.setattr(EngineSession, "_notify_persistence_changed", _no_persist)
    app = server.create_app()
    headers = {"Authorization": f"Bearer {generate_token()}", "X-Kollab-Session-Source": "webui"}
    workspace = tmp_path / "ws"
    workspace.mkdir()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            client.spawned, client.workspace, client.home = spawned, str(workspace), tmp_path
            yield client
        server.get_session_registry().clear()


async def start(client, **extra):
    body = {"identity": "lapis", "profile": "alpha", "workspace": client.workspace, **extra}
    return await client.post("/sessions", json=body)


async def pick(client, session_id, model, effort="", **extra):
    body = {"name": "beta", "model": model, "effort": effort, **extra}
    return await client.post(f"/sessions/{session_id}/profile", json=body)


def stored():
    return json.loads(agent_models.store_path().read_text())


@pytest.mark.asyncio
async def test_pick_survives_restart_and_sidebar_start(engine):
    first = (await start(engine)).json()
    assert (await pick(engine, first["session_id"], "m-two", "high")).status_code == 200
    server.get_session_registry().clear()  # the app restarted: no session is left, the store is on disk
    again = await start(engine, profile="default", restore_pick=True)
    assert again.status_code == 200, again.text
    body = again.json()
    assert (body["profile"], body["model"], body["effort"]) == ("beta", "m-two", "high")
    assert body["pick_restore"] == {"profile": "beta", "model": "m-two", "effort": "high"}
    # restored before the daemon existed: its first turn is on the pick, not a default
    assert engine.spawned[-1] == {"profile": "beta", "model": "m-two", "effort": "high"}


@pytest.mark.asyncio
async def test_empty_effort_is_not_compared(engine):
    first = (await start(engine)).json()
    await pick(engine, first["session_id"], "m-two", "")
    server.get_session_registry().clear()
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert body["pick_restore"] == {"profile": "beta", "model": "m-two", "effort": ""}
    assert "error" not in body["pick_restore"]


@pytest.mark.asyncio
async def test_first_start_without_a_saved_pick_is_unchanged(engine):
    body = (await start(engine, restore_pick=True)).json()
    assert body["profile"] == "alpha" and "pick_restore" not in body
    assert engine.spawned[-1] == {"profile": "alpha"}
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_a_default_or_retry_does_not_pin_the_agent(engine):
    first = (await start(engine)).json()
    assert (await pick(engine, first["session_id"], "m-auto", "low", remember=False)).status_code == 200
    assert not agent_models.store_path().exists()
    await pick(engine, first["session_id"], "m-mine", "")  # a user's own pick
    assert stored()[f"{Path(engine.workspace).resolve()}\nlapis"]["model"] == "m-mine"


@pytest.mark.asyncio
async def test_failed_switch_records_nothing(engine):
    first = (await start(engine)).json()
    bad = await engine.post(f"/sessions/{first['session_id']}/profile", json={"name": "gone", "model": "m"})
    assert bad.status_code == 400
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_missing_profile_stops_the_start_with_a_reason(engine):
    first = (await start(engine)).json()
    await pick(engine, first["session_id"], "m-two", "high")
    server.get_session_registry().clear()
    write_config(engine.home, {"alpha": PROFILES["alpha"]})  # beta was removed
    before = len(engine.spawned)
    response = await start(engine, profile="default", restore_pick=True)
    assert response.status_code == 409
    assert "beta" in response.json()["detail"] and "no longer exists" in response.json()["detail"]
    assert len(engine.spawned) == before  # no daemon, so no turn on a default model


@pytest.mark.asyncio
async def test_damaged_store_stops_the_start_and_is_not_overwritten(engine):
    path = agent_models.store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    response = await start(engine, restore_pick=True)
    assert response.status_code == 409 and "could not be read" in response.json()["detail"]
    assert path.read_text() == "{not json"
    first = (await start(engine)).json()  # a plain New Session still works
    saved = await pick(engine, first["session_id"], "m-two")
    assert "could not be saved" in saved.json()["pick_save_warning"]
    assert path.read_text() == "{not json"


@pytest.mark.asyncio
async def test_daemon_that_ignores_the_saved_pick_is_reported(engine, monkeypatch):
    first = (await start(engine)).json()
    await pick(engine, first["session_id"], "m-two", "high")
    server.get_session_registry().clear()

    async def stubborn(self, on_spawned=None, **_):  # an env override keeps the daemon on its own model
        self.daemon = SimpleNamespace(
            identity="lapis", state=FakeState("beta", "env-model", ""), alive=True, pid=1, socket_path=""
        )

    monkeypatch.setattr(EngineSession, "initialize", stubborn)
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert "kept model env-model" in body["pick_restore"]["error"]


@pytest.mark.asyncio
async def test_store_and_global_config_hold_no_secrets_or_defaults(engine):
    first = (await start(engine)).json()
    await pick(engine, first["session_id"], "m-two", "high")
    text = agent_models.store_path().read_text()
    assert "sk-x" not in text and "127.0.0.1" not in text
    config = json.loads((engine.home / ".kollab" / "config.json").read_text())
    assert "active_profile" not in config["kollabor"]["llm"]  # a pick never rewrites the global default


@pytest.mark.asyncio
async def test_pick_is_on_the_command_line_of_a_respawned_daemon(monkeypatch):
    pool = daemon_pool.DaemonPool()
    from unittest.mock import AsyncMock, patch

    handle = SimpleNamespace(connect=AsyncMock(), identity="lapis")
    with (
        patch.object(daemon_pool.subprocess, "Popen", return_value=SimpleNamespace()) as popen,
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", AsyncMock(return_value="/tmp/k.sock")),
    ):
        await pool.spawn("s1", workspace="/tmp", profile="beta", model="m-two", effort="high")
        await pool.spawn("s2", workspace="/tmp", profile="beta", model="m-two")
    first, second = (c.args[0] for c in popen.call_args_list if "--detached" in c.args[0])
    assert first[first.index("--model") + 1] == "m-two" and first[first.index("--effort") + 1] == "high"
    assert "--effort" not in second


@pytest.mark.asyncio
async def test_outdated_agent_restart_respawns_on_the_live_pick(engine):
    # restart_outdated_agent re-runs initialize() on the same session, whose spawn reads launch_pick
    first = (await start(engine)).json()
    await pick(engine, first["session_id"], "m-two", "high")
    session = server.get_session_registry()[first["session_id"]]
    assert session.launch_pick == {"model": "m-two", "effort": "high"}
    await session.initialize()
    assert engine.spawned[-1] == {"profile": "beta", "model": "m-two", "effort": "high"}  # the picked profile too


def key(engine, name="lapis"):
    return f"{Path(engine.workspace).resolve()}\n{name}"


@pytest.mark.asyncio
async def test_harness_pick_reaches_the_daemon_before_it_is_ready_never_as_launch_flags(engine):
    agent_models.remember("lapis", engine.workspace, "harness", "opus-x", "max")
    body = (await start(engine, profile="default", restore_pick=True)).json()
    # the pick travels with the spawn (in its environment), so the harness takes it while it starts, before
    # any turn can reach it; nothing is applied afterwards, so there is no window on its default
    assert engine.spawned[-1] == {"profile": "harness", "model": "opus-x", "effort": "max", "harness": True}
    assert FakeState.panel_calls == []
    assert body["pick_restore"] == {"profile": "harness", "model": "opus-x", "effort": "max"}


@pytest.mark.asyncio
async def test_harness_that_refuses_the_saved_pick_is_reported(engine):
    agent_models.remember("lapis", engine.workspace, "harness", "opus-x", "max")
    FakeState.panel_ok = False  # the fake harness keeps its own default
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert "instead of the saved pick" in body["pick_restore"]["error"]


@pytest.mark.asyncio
async def test_harness_pick_is_respawned_in_the_environment_never_as_flags(engine):
    first = (await start(engine, profile="harness")).json()
    resp = await engine.post(f"/sessions/{first['session_id']}/profile", json={"name": "harness", "model": "opus-x"})
    assert resp.status_code == 200
    session = server.get_session_registry()[first["session_id"]]
    assert session.launch_pick_profile == "harness"
    await session.initialize()  # restart_outdated_agent re-runs this
    assert engine.spawned[-1]["harness"] is True and engine.spawned[-1]["model"] == "opus-x"


@pytest.mark.asyncio
async def test_spawn_gives_a_harness_its_pick_in_the_environment_not_on_the_command_line(monkeypatch):
    pool = daemon_pool.DaemonPool()
    from unittest.mock import AsyncMock, patch

    monkeypatch.setenv("KOLLAB_ACP_LAUNCH_PICK", '{"profile": "stale", "model": "old", "effort": ""}')
    handle = SimpleNamespace(connect=AsyncMock(), identity="lapis")
    with (
        patch.object(daemon_pool.subprocess, "Popen", return_value=SimpleNamespace()) as popen,
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", AsyncMock(return_value="/tmp/k.sock")),
    ):
        await pool.spawn("s1", workspace="/tmp", profile="harness", model="opus-x", effort="max", harness_pick=True)
        await pool.spawn("s2", workspace="/tmp", profile="beta")
    calls = [c for c in popen.call_args_list if "--detached" in c.args[0]]
    argv, env = calls[0].args[0], calls[0].kwargs["env"]
    assert "--model" not in argv and "--effort" not in argv
    assert json.loads(env["KOLLAB_ACP_LAUNCH_PICK"]) == {"profile": "harness", "model": "opus-x", "effort": "max"}
    assert "KOLLAB_ACP_LAUNCH_PICK" not in calls[1].kwargs["env"]  # another agent never inherits a pick


@pytest.mark.asyncio
async def test_a_harness_switch_that_is_not_a_pick_writes_nothing(engine):
    first = (await start(engine, profile="harness")).json()
    resp = await engine.post(f"/sessions/{first['session_id']}/profile", json={"name": "harness", "remember": False})
    assert resp.status_code == 200 and "pick_save_warning" not in resp.json()
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_blank_effort_clears_a_profiles_configured_effort_on_start(engine):
    # blank is the picker's "no level" row: the model's own default, which overrides what the profile configures
    agent_models.remember("lapis", engine.workspace, "lvl", "m-two", "")
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert body["effort"] == "" and "error" not in body["pick_restore"]


@pytest.mark.asyncio
async def test_blank_effort_that_cannot_be_cleared_is_reported(engine, monkeypatch):
    agent_models.remember("lapis", engine.workspace, "lvl", "m-two", "")

    async def refuse(self, name, model=None, effort=None, **_):
        raise ValueError("effort cannot be cleared")

    monkeypatch.setattr(FakeState, "set_active_profile", refuse)
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert "could not clear its configured effort" in body["pick_restore"]["error"]


@pytest.mark.asyncio
async def test_unconfirmed_model_is_not_recorded_and_says_so(engine, monkeypatch):
    first = (await start(engine)).json()
    monkeypatch.setattr(FakeState, "silent_model", True, raising=False)
    saved = (await pick(engine, first["session_id"], "m-two", "high")).json()
    assert "did not confirm" in saved["pick_save_warning"]
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_retired_catalog_model_stops_the_start(engine, monkeypatch):
    # the catalog fact this relies on is stated here, so a catalog update cannot change the test
    monkeypatch.setattr(sessions_routes, "_retired_model", lambda profile, model: model == "retired-model")
    agent_models.remember("lapis", engine.workspace, "oai", "retired-model", "")
    before = len(engine.spawned)
    response = await start(engine, profile="default", restore_pick=True)
    assert response.status_code == 409 and "retired" in response.json()["detail"]
    assert len(engine.spawned) == before


@pytest.mark.asyncio
async def test_a_model_the_catalog_does_not_know_still_starts(engine):
    agent_models.remember("lapis", engine.workspace, "alpha", "my-own-finetune", "")
    assert (await start(engine, profile="default", restore_pick=True)).status_code == 200


@pytest.mark.asyncio
async def test_session_without_an_identity_says_its_pick_cannot_be_kept(engine):
    first = (await start(engine)).json()
    session = server.get_session_registry()[first["session_id"]]
    session.daemon.identity, session.requested_identity = "", None
    saved = (await pick(engine, first["session_id"], "m-two")).json()
    assert "no agent identity" in saved["pick_save_warning"]


@pytest.mark.asyncio
async def test_a_hand_picked_model_rides_on_the_start_and_is_kept(engine):
    body = (await start(engine, model="m-two", effort="high", remember=True)).json()
    # on the daemon's launch, so no turn (a mesh message included) can reach it on the profile's own model first
    assert engine.spawned[-1] == {"profile": "alpha", "model": "m-two", "effort": "high"}
    assert (body["model"], body["effort"]) == ("m-two", "high") and "error" not in body["pick_restore"]
    assert FakeState.panel_calls == []  # nothing was applied after the start
    assert list(stored().values()) == [{"profile": "alpha", "model": "m-two", "effort": "high"}]


@pytest.mark.asyncio
async def test_a_default_that_rides_on_the_start_is_not_kept(engine):
    body = (await start(engine, model="m-two", effort="high")).json()  # a folder default: remember is off
    assert engine.spawned[-1] == {"profile": "alpha", "model": "m-two", "effort": "high"}
    assert "error" not in body["pick_restore"] and not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_a_hand_picked_harness_model_rides_on_the_start_in_the_environment(engine):
    body = (await start(engine, profile="harness", model="opus-x", effort="max", remember=True)).json()
    assert engine.spawned[-1] == {"profile": "harness", "model": "opus-x", "effort": "max", "harness": True}
    assert "error" not in body["pick_restore"]
    assert list(stored().values()) == [{"profile": "harness", "model": "opus-x", "effort": "max"}]


@pytest.mark.asyncio
async def test_a_chosen_pick_the_daemon_ignored_is_reported_and_not_kept(engine):
    FakeState.panel_ok = False  # the fake harness keeps its own default
    body = (await start(engine, profile="harness", model="opus-x", effort="max", remember=True)).json()
    assert "instead of the chosen pick" in body["pick_restore"]["error"]
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_a_respawn_gives_a_pick_only_to_the_profile_it_was_made_for(engine):
    first = (await start(engine, profile="harness")).json()
    sid = first["session_id"]
    await engine.post(f"/sessions/{sid}/profile", json={"name": "harness", "model": "opus-x", "effort": "max"})
    session = server.get_session_registry()[sid]
    # an automatic switch to another profile is not a pick: the harness's model must not follow it there
    assert (await engine.post(f"/sessions/{sid}/profile", json={"name": "beta", "remember": False})).status_code == 200
    await session.initialize()
    assert engine.spawned[-1] == {"profile": "beta"}
    # a user's pick on that profile is its own, and travels as launch flags (a native profile), never the environment
    await pick(engine, sid, "m-two", "high")
    await session.initialize()
    assert engine.spawned[-1] == {"profile": "beta", "model": "m-two", "effort": "high"}
    # and back on the harness, its pick travels in the environment again
    await engine.post(f"/sessions/{sid}/profile", json={"name": "harness", "model": "opus-x"})
    await session.initialize()
    assert engine.spawned[-1] == {"profile": "harness", "model": "opus-x", "effort": "", "harness": True}


@pytest.mark.asyncio
async def test_the_real_spawn_call_gets_the_harness_flag_from_the_profile_it_starts(tmp_path, monkeypatch):
    from kollabor_engine import session as session_module  # type: ignore[import-not-found]

    from kollabor_ai.profile_manager import LLMProfile  # type: ignore[import-not-found]

    calls = []

    class Pool:
        async def spawn(self, session_id, **kwargs):
            calls.append(kwargs)
            raise RuntimeError("stop after spawn")

    monkeypatch.setattr(session_module, "get_daemon_pool", lambda: Pool())
    harness = LLMProfile(name="harness", provider="acp", command=(sys.executable,))
    native = LLMProfile(name="beta", provider="custom", model="m", api_key="k", base_url="http://127.0.0.1:9/v1")
    session = EngineSession(session_id="s1", profile=native, workspace=str(tmp_path), identity="lapis")
    session.launch_pick, session.launch_pick_profile = {"model": "opus-x", "effort": "max"}, "harness"
    for profile in (native, harness):
        session.profile = profile
        with pytest.raises(RuntimeError):
            await session.initialize()
    stale, current = calls
    assert (stale["model"], stale["effort"], stale["harness_pick"]) == (None, None, False)  # not beta's pick
    assert (current["model"], current["effort"], current["harness_pick"]) == ("opus-x", "max", True)


@pytest.mark.asyncio
async def test_a_pick_with_no_level_asks_the_daemon_to_clear_the_profiles_level_at_launch(tmp_path, monkeypatch):
    from kollabor_engine import session as session_module  # type: ignore[import-not-found]

    from kollabor_ai.profile_manager import LLMProfile  # type: ignore[import-not-found]

    calls = []

    class Pool:
        async def spawn(self, session_id, **kwargs):
            calls.append(kwargs)
            raise RuntimeError("stop after spawn")

    monkeypatch.setattr(session_module, "get_daemon_pool", lambda: Pool())
    native = LLMProfile(name="beta", provider="custom", model="m", api_key="k", base_url="http://127.0.0.1:9/v1")
    session = EngineSession(session_id="s1", profile=native, workspace=str(tmp_path), identity="lapis")
    for pick_made in ({"model": "m-two", "effort": ""}, {"model": "m-two", "effort": "high"}, {}):
        session.launch_pick = pick_made
        with pytest.raises(RuntimeError):
            await session.initialize()
    blank, leveled, none = calls
    assert (blank["clear_effort"], blank["effort"]) == (True, None)  # launch clears it: no turn runs on the old level
    assert (leveled["clear_effort"], leveled["effort"]) == (False, "high")
    assert none["clear_effort"] is False  # no pick at all leaves the profile alone


@pytest.mark.asyncio
async def test_spawn_signals_the_clear_in_the_environment_for_a_native_daemon_only(monkeypatch):
    pool = daemon_pool.DaemonPool()
    from unittest.mock import AsyncMock, patch

    monkeypatch.setenv("KOLLAB_LAUNCH_CLEAR_EFFORT", "1")  # never inherited from the engine's own environment
    handle = SimpleNamespace(connect=AsyncMock(), identity="lapis")
    with (
        patch.object(daemon_pool.subprocess, "Popen", return_value=SimpleNamespace()) as popen,
        patch.object(daemon_pool, "DaemonHandle", return_value=handle),
        patch.object(pool, "_await_socket", AsyncMock(return_value="/tmp/k.sock")),
    ):
        await pool.spawn("s1", workspace="/tmp", profile="beta", model="m-two", clear_effort=True)
        await pool.spawn("s2", workspace="/tmp", profile="beta")
        await pool.spawn(
            "s3", workspace="/tmp", profile="harness", model="opus-x", harness_pick=True, clear_effort=True
        )
    envs = [c.kwargs["env"] for c in popen.call_args_list if "--detached" in c.args[0]]
    assert envs[0]["KOLLAB_LAUNCH_CLEAR_EFFORT"] == "1"
    assert "KOLLAB_LAUNCH_CLEAR_EFFORT" not in envs[1] and "KOLLAB_LAUNCH_CLEAR_EFFORT" not in envs[2]


@pytest.mark.asyncio
async def test_a_chosen_pick_the_daemon_ignored_says_chosen_not_saved(engine):
    FakeState.panel_ok = False
    chosen = (await start(engine, profile="harness", model="opus-x", effort="max", remember=True)).json()
    assert "instead of the chosen pick" in chosen["pick_restore"]["error"]
    agent_models.remember("lapis", engine.workspace, "harness", "opus-x", "max")
    again = (await start(engine, profile="default", restore_pick=True)).json()
    assert "instead of the saved pick" in again["pick_restore"]["error"]


@pytest.mark.asyncio
async def test_a_switch_that_is_not_remembered_leaves_no_old_pick_for_a_restart_agent(engine):
    first = (await start(engine)).json()
    sid = first["session_id"]
    await pick(engine, sid, "m1")  # remembered: alpha-or-beta / m1 (the helper picks on beta)
    session = server.get_session_registry()[sid]
    assert session.launch_pick == {"model": "m1", "effort": ""}
    # an automatic switch to alpha is not a pick; Restart Agent must use alpha's own defaults, not beta's m1
    resp = await engine.post(f"/sessions/{sid}/profile", json={"name": "alpha", "remember": False})
    assert resp.status_code == 200
    session._outdated_restart_pending = True  # the real restart_outdated_agent entry, past the Hub handshake
    assert await session.restart_outdated_agent() == {"restarting": True, "waiting_for_turn": False}
    assert engine.spawned[-1] == {"profile": "alpha"}


@pytest.mark.asyncio
async def test_a_harness_pick_does_not_leave_the_harness_flag_on_a_native_respawn(engine):
    first = (await start(engine, profile="harness", model="opus-x", effort="max", remember=True)).json()
    sid = first["session_id"]
    session = server.get_session_registry()[sid]
    await engine.post(f"/sessions/{sid}/profile", json={"name": "alpha", "remember": False})
    await session.initialize()
    assert engine.spawned[-1] == {"profile": "alpha"}  # no pick, and no harness flag, on the native profile


@pytest.mark.asyncio
async def test_a_restart_returns_an_agent_to_its_last_explicit_pick_not_to_an_automatic_one(engine):
    """Proposed semantics, pending the operator's choice (this test pins what the code does today): what an agent is
    remembered to run is its last pick made by hand. An automatic switch (a default, a Learn launch, a retry)
    changes what runs now, never what a restart or Start returns to."""
    sid = (await start(engine)).json()["session_id"]
    await pick(engine, sid, "m1", "high")  # by hand: beta / m1 / high
    resp = await pick(engine, sid, "m3", "", remember=False)  # automatic, same profile
    assert resp.status_code == 200 and resp.json()["model"] == "m3"  # it runs now
    assert list(stored().values()) == [{"profile": "beta", "model": "m1", "effort": "high"}]  # but is not kept
    session = server.get_session_registry()[sid]
    session._outdated_restart_pending = True  # the real restart_outdated_agent entry, past the Hub handshake
    assert await session.restart_outdated_agent() == {"restarting": True, "waiting_for_turn": False}
    assert engine.spawned[-1] == {"profile": "beta", "model": "m1", "effort": "high"}


@pytest.mark.asyncio
async def test_a_restart_on_another_profile_uses_its_defaults_and_start_still_returns_to_the_pick(engine):
    sid = (await start(engine)).json()["session_id"]
    await pick(engine, sid, "m1", "high")  # beta / m1 / high, by hand
    assert (await engine.post(f"/sessions/{sid}/profile", json={"name": "alpha", "remember": False})).status_code == 200
    session = server.get_session_registry()[sid]
    session._outdated_restart_pending = True
    await session.restart_outdated_agent()
    assert engine.spawned[-1] == {"profile": "alpha"}  # alpha's own defaults: beta's pick does not follow it
    server.get_session_registry().clear()  # the app restarted
    again = (await start(engine, profile="default", restore_pick=True)).json()
    assert (again["profile"], again["model"], again["effort"]) == ("beta", "m1", "high")  # the agent's own pick
