"""POST /sessions/{id}/restart-agent returns an outdated agent to its saved pick (#2312).

Real here: the HTTP route, the non-pending branch (state.restart_agent() refuses as a too-old agent, so the route
falls back to EngineSession.restart_outdated_agent), the Hub identity checks, the idle wait, the shutdown wait,
EngineSession.shutdown (its task and daemon clearing run; DaemonPool.stop is a no-op, because the fake spawn
registers no pool handle), the pending-flag lifecycle, and the pick/profile the session hands to initialize().
Stubbed edges only: the Hub registry (HubBridge), the agent's socket messenger (AgentMessenger status and shutdown
signal), and the process spawn inside initialize() (a fake that records what it was given, then calls on_spawned
like DaemonPool.spawn does). Not exercised: a real Hub, a real stop and re-exec, a real daemon."""

# ruff: noqa: F811  (the engine fixture is imported, then named as a test argument)
import pytest
from kollabor_engine import server  # type: ignore[import-not-found]
from kollabor_engine import session as session_module  # type: ignore[import-not-found]
from kollabor_engine.session import EngineSession  # type: ignore[import-not-found]
from test_issue_2312_agent_model_persistence import FakeState, engine, pick, start  # noqa: F401

from plugins.hub.messenger import AgentMessenger  # type: ignore[import-not-found]

PRESENCE = {"agent_id": "img-1", "pid": 4242, "started_at": 111.0}
TOO_OLD = "this agent is too old to restart itself: quit it and start it again"


@pytest.fixture
def old_agent(engine, monkeypatch):
    """Make the session's daemon look like a pre-restart-RPC agent and stub the Hub edges around it."""
    calls = {"shutdown": [], "initialize": []}

    class FakeBridge:
        def get_agent_by_identity(self, identity, use_cache=True, project=None):
            return dict(PRESENCE)

    async def too_old(*_a, **_k):
        raise ValueError(TOO_OLD)

    def arm(session):
        calls["initialize"].clear()  # drop the create's own launch: only the restart's counts
        daemon = session.daemon
        daemon.pid, daemon._daemon_image, daemon.socket_path = 4242, "img-1", "/sock/old"
        daemon.project, daemon.alive = session.workspace, True
        daemon.state.restart_agent = too_old

        async def signal_shutdown(socket_path, **kwargs):
            calls["shutdown"].append((socket_path, kwargs["agent_id"]))
            daemon.alive = False  # the old process exits
            return True

        async def request_status(socket_path, timeout=3.0):
            return {"state": "idle"}

        monkeypatch.setattr(AgentMessenger, "request_status", staticmethod(request_status))
        monkeypatch.setattr(AgentMessenger, "signal_shutdown", staticmethod(signal_shutdown))
        generation = staticmethod(lambda a, p, s: {"agent_id": a, "pid": p, "started_at": s})
        monkeypatch.setattr(AgentMessenger, "shutdown_generation", generation)

    monkeypatch.setattr(session_module, "HubBridge", FakeBridge)
    spawn = EngineSession.initialize  # the engine fixture's fake: records the launch and installs a new daemon

    async def initialize(self, on_spawned=None, **kwargs):
        calls["initialize"].append({"pending_during": self._outdated_restart_pending, **kwargs})
        await spawn(self, on_spawned=on_spawned, **kwargs)
        if on_spawned is not None:
            await on_spawned(self)  # DaemonPool.spawn calls this once the daemon is up

    monkeypatch.setattr(EngineSession, "initialize", initialize)
    engine.calls, engine.arm = calls, arm
    return engine


@pytest.mark.asyncio
async def test_restart_route_respawns_the_agent_on_its_saved_pick(old_agent):
    sid = (await start(old_agent)).json()["session_id"]
    await pick(old_agent, sid, "m1", "high")  # by hand: beta / m1 / high, remembered
    session = server.get_session_registry()[sid]
    old_agent.arm(session)
    assert session._outdated_restart_pending is False  # not set by hand: the route has to take the non-pending path

    resp = await old_agent.post(f"/sessions/{sid}/restart-agent")

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "session_id": sid, "restarting": True, "waiting_for_turn": False}
    assert old_agent.calls["shutdown"] == [("/sock/old", "img-1")]  # the old agent was told to stop
    assert old_agent.spawned[-1] == {"profile": "beta", "model": "m1", "effort": "high"}  # what initialize() launched
    handoff = {"pending_during": True, "resume_conversation_id": session.conversation_id}
    assert old_agent.calls["initialize"] == [handoff]
    assert session._outdated_restart_pending is False  # on_spawned cleared it


@pytest.mark.asyncio
async def test_restart_route_keeps_the_retry_pending_when_the_respawn_fails(old_agent, monkeypatch):
    sid = (await start(old_agent)).json()["session_id"]
    await pick(old_agent, sid, "m1", "high")
    session = server.get_session_registry()[sid]
    old_agent.arm(session)

    async def refuse(self, on_spawned=None, **_):
        raise RuntimeError("exec failed")

    monkeypatch.setattr(EngineSession, "initialize", refuse)

    resp = await old_agent.post(f"/sessions/{sid}/restart-agent")

    assert resp.status_code == 409 and "could not start it again" in resp.json()["detail"]
    assert session._outdated_restart_pending is True
    # the old agent is gone and the retry is armed; a second call is not exercised here
