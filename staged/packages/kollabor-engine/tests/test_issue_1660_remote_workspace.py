"""Remote folder facts do not wait behind unrelated attachment facts (#1660)."""

import asyncio
from types import SimpleNamespace

import kollabor_engine.routes.sessions as sessions_route
import pytest
from kollabor_engine import server
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_remote_workspace_hydrates_while_profile_and_approval_reads_are_slow():
    profile_started = asyncio.Event()
    approval_started = asyncio.Event()
    workspace_started = asyncio.Event()
    release_profile = asyncio.Event()
    release_approval = asyncio.Event()

    class State:
        async def get_active_profile(self):
            profile_started.set()
            await release_profile.wait()
            return SimpleNamespace(name="default", model="test", provider="test")

        async def get_permission_state(self):
            approval_started.set()
            await release_approval.wait()
            return SimpleNamespace(approval_mode="confirm_all")

        async def get_system_info(self):
            workspace_started.set()
            return SimpleNamespace(cwd="/remote/project")

    session = EngineSession(session_id="remote@device", profile=None, workspace=None)
    session.device = "device"
    session.daemon = SimpleNamespace(
        state=State(), alive=True, identity="coder", agent_name="coder", pid=0
    )
    task = asyncio.create_task(session._read_agent_facts())
    try:
        await asyncio.wait_for(profile_started.wait(), timeout=5)
        await asyncio.wait_for(approval_started.wait(), timeout=5)
        await asyncio.wait_for(workspace_started.wait(), timeout=5)
        release_profile.set()
        release_approval.set()
        await task
        assert session.workspace == "/remote/project"
        assert session.device == "device"
    finally:
        release_profile.set()
        release_approval.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_existing_remote_session_refreshes_workspace_when_reopened():
    class State:
        ready = False

        async def get_active_profile(self):
            return SimpleNamespace(name="default", model="test", provider="test")

        async def get_permission_state(self):
            return SimpleNamespace(approval_mode="confirm_all")

        async def get_system_info(self):
            return SimpleNamespace(cwd="/remote/project" if self.ready else None)

    session = EngineSession(session_id="remote@device", profile=None, workspace=None)
    session.device = "device"
    session.daemon = SimpleNamespace(state=State(), alive=True)
    await session._read_agent_facts()
    assert session.workspace is None
    session.daemon.state.ready = True
    server._sessions[session.session_id] = session
    try:
        reopened = await server.open_named_session(
            SimpleNamespace(path_params={"session_id": session.session_id})
        )
        assert reopened is session
        assert reopened._facts_task is not None
        await asyncio.wait_for(reopened._facts_task, timeout=5)
        assert reopened.workspace == "/remote/project"
    finally:
        server._sessions.pop(session.session_id, None)


@pytest.mark.asyncio
async def test_remote_workspace_refreshes_during_session_list_reconnect(monkeypatch):
    class State:
        ready = False

        async def get_active_profile(self):
            return SimpleNamespace(name="default", model="test", provider="test")

        async def get_permission_state(self):
            return SimpleNamespace(approval_mode="confirm_all")

        async def get_system_info(self):
            return SimpleNamespace(cwd="/remote/project" if self.ready else None)

    session = EngineSession(session_id="remote-list@device", profile=None, workspace=None)
    session.device = "device"
    session.daemon = SimpleNamespace(
        state=State(), alive=True, identity="coder", agent_name="coder", pid=0
    )
    await session._read_agent_facts()
    session.daemon.state.ready = True
    registry = sessions_route.get_session_registry()
    registry[session.session_id] = session
    monkeypatch.setattr(sessions_route.HubBridge, "discover_sessions", lambda self, use_cache=False: [])

    async def no_network(_registry, **_kwargs):
        return {"device": "", "remote": []}

    monkeypatch.setattr(sessions_route, "_network_snapshot", no_network)
    try:
        await sessions_route.list_sessions()
        assert session._facts_task is not None
        await asyncio.wait_for(session._facts_task, timeout=5)
        assert session.workspace == "/remote/project"
    finally:
        registry.pop(session.session_id, None)
