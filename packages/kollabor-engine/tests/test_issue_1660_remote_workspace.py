"""Remote folder facts do not wait behind unrelated attachment facts (#1660)."""

import asyncio
from types import SimpleNamespace

import pytest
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
    session.daemon = SimpleNamespace(state=State(), alive=True)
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
