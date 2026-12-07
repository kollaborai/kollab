"""A model and effort an agent was picked onto survive a restart and a sidebar Start (#2312).

Driven through the real routes (POST /sessions, POST /sessions/{id}/profile) with a fake daemon, so what is
pinned is the route behavior: the pick is recorded from the daemon's answer, Start puts it on the daemon's
command line before any turn, and a pick that cannot be honored stops the start with a reason."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from kollabor_engine import agent_models, daemon_pool, server  # type: ignore[import-not-found]
from kollabor_engine.auth import generate_token  # type: ignore[import-not-found]
from kollabor_engine.session import EngineSession  # type: ignore[import-not-found]

PROFILES = {
    name: {"provider": "custom", "model": f"{name}-default", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-x"}
    for name in ("alpha", "beta")
}


PROFILES["oai"] = {"provider": "openai", "model": "gpt-5.6-luna", "api_key": "sk-x", "base_url": "http://127.0.0.1:9/v1"}
PROFILES["harness"] = {"provider": "acp", "command": ["/bin/true"]}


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
        self.model = model or PROFILES[name]["model"]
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
        # the daemon starts on the profile, then on whatever --model/--effort the engine put on its command line
        spawned.append({"profile": self.profile.name, **self.launch_pick})
        state = FakeState(
            self.profile.name, self.launch_pick.get("model") or self.profile.model, self.launch_pick.get("effort", "")
        )
        self.daemon = SimpleNamespace(identity=self.requested_identity, state=state, alive=True, pid=1, socket_path="")

    monkeypatch.setattr(EngineSession, "initialize", fake_initialize)
    monkeypatch.setattr(EngineSession, "_notify_persistence_changed", lambda self: None)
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
async def test_harness_pick_is_applied_after_start_never_as_launch_flags(engine):
    agent_models.remember("lapis", engine.workspace, "harness", "opus-x", "max")
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert engine.spawned[-1] == {"profile": "harness"}  # --model/--effort would crash an ACP daemon
    assert FakeState.panel_calls == [("model", "pick", {"model": "opus-x", "level": "max", "profile": "harness"})]
    assert body["pick_restore"]["profile"] == "harness"


@pytest.mark.asyncio
async def test_harness_that_refuses_the_saved_pick_is_reported(engine):
    agent_models.remember("lapis", engine.workspace, "harness", "opus-x", "max")
    FakeState.panel_ok = False
    body = (await start(engine, profile="default", restore_pick=True)).json()
    assert "harness refused the model" in body["pick_restore"]["error"]


@pytest.mark.asyncio
async def test_harness_pick_never_becomes_a_launch_flag_on_respawn(engine):
    first = (await start(engine, profile="harness")).json()
    resp = await engine.post(f"/sessions/{first['session_id']}/profile", json={"name": "harness", "model": "opus-x"})
    assert resp.status_code == 200
    assert server.get_session_registry()[first["session_id"]].launch_pick == {}


@pytest.mark.asyncio
async def test_unconfirmed_model_is_not_recorded_and_says_so(engine, monkeypatch):
    first = (await start(engine)).json()
    monkeypatch.setattr(FakeState, "silent_model", True, raising=False)
    saved = (await pick(engine, first["session_id"], "m-two", "high")).json()
    assert "did not confirm" in saved["pick_save_warning"]
    assert not agent_models.store_path().exists()


@pytest.mark.asyncio
async def test_retired_catalog_model_stops_the_start(engine):
    agent_models.remember("lapis", engine.workspace, "oai", "gpt-4.1", "")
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
