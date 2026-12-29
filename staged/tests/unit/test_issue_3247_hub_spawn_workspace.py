"""Spawned agents retain the parent's Hub while using its current workspace."""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from plugins.agent_orchestrator.orchestrator import AgentOrchestrator
from plugins.hub.plugin import HubPlugin
from plugins.hub.project_scope import resolve_project_root


@pytest.mark.asyncio
async def test_spawn_after_workspace_set_preserves_hub_and_working_folder(tmp_path):
    folder_a, folder_b = tmp_path / "a", tmp_path / "b"
    folder_a.mkdir()
    folder_b.mkdir()
    old_cwd = Path.cwd()
    resolve_project_root.cache_clear()
    try:
        os.chdir(folder_a)
        with patch.dict(os.environ, {}, clear=True):
            orchestrator = AgentOrchestrator(session_init_delay=0)
            executor = object.__new__(ToolExecutor)
            executor.workspace = folder_a
            executor.file_ops_executor = SimpleNamespace(project_root=folder_a)
            switched = await executor._execute_workspace_set({"path": str(folder_b)})
            assert switched.success
            proc = MagicMock(pid=123)
            with (
                patch("kollabor_config.proc_ctl.start_child", return_value=proc) as start,
                patch("plugins.agent_orchestrator.orchestrator.threading.Thread"),
                patch.object(orchestrator, "_run_or_schedule", new_callable=AsyncMock) as schedule,
            ):
                assert await orchestrator.spawn("beryl", "inspect", identity="beryl")
                schedule.call_args.args[0].close()
            assert start.call_args.kwargs["cwd"] == str(folder_b)
            assert start.call_args.kwargs["env"]["KOLLAB_PROJECT_ROOT"] == str(folder_a)
    finally:
        os.chdir(old_cwd)
        resolve_project_root.cache_clear()


class _Bus:
    def __init__(self, orchestrator):
        self.orchestrator = SimpleNamespace(orchestrator=orchestrator)
        self.profile = SimpleNamespace(
            active_profile_name="openai-oauth",
            get_profile=lambda _: SimpleNamespace(provider="openai", get_provider=lambda: "openai"),
        )
        self.agent = SimpleNamespace(get_agent=lambda _: SimpleNamespace(profile=""))

    def get_service(self, name):
        return {"agent_orchestrator": self.orchestrator, "profile_manager": self.profile,
                "agent_manager": self.agent}.get(name)


@pytest.mark.asyncio
@pytest.mark.parametrize("already_running", [False, True])
async def test_spawn_failure_explains_timeout_or_running_workspace(already_running):
    session = SimpleNamespace(is_alive=True, workspace="/work/folder-b")
    orchestrator = SimpleNamespace(
        spawn=AsyncMock(return_value=not already_running), agents={"beryl": session}
    )
    plugin = HubPlugin(event_bus=_Bus(orchestrator))
    plugin._identity = SimpleNamespace(identity="parent", profile="openai-oauth")
    plugin._presence = SimpleNamespace(scan_all_presence=lambda: [])
    plugin._change_feed = None
    persona = SimpleNamespace(name="beryl", agent="coder")
    with (
        patch("plugins.hub.plugin.find_persona", return_value=persona),
        patch.object(plugin, "_wait_for_spawn_presence", new=AsyncMock(return_value=False)),
    ):
        result = await plugin._handle_spawn_command({"name": "beryl", "task": "inspect"})
    if already_running:
        assert "already running" in result.lower()
        assert "/work/folder-b" in result
    else:
        assert "may still be starting" in result.lower()
