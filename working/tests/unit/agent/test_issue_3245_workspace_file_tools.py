"""File tools follow successful workspace switches."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from kollabor_agent.tool_executor import ToolExecutor


def test_file_tools_follow_workspace_switch(tmp_path, monkeypatch):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.chdir(first)
    monkeypatch.setattr(
        "kollabor_agent.file_operations_executor.get_project_data_dir",
        lambda root: tmp_path / "data" / root.name,
    )
    bus = MagicMock()
    bus.emit_with_hooks = AsyncMock(return_value={})
    executor = ToolExecutor(MagicMock(), bus, workspace=first)

    async def run():
        async def call(kind, **params):
            return await executor.execute_tool({"type": kind, "id": kind, **params})

        switched = await call("workspace_set", path=str(second))
        assert switched.success, switched.error
        created = await call("file_create", file="probe.md", content="hello café")
        assert created.success, created.error
        assert (second / "probe.md").read_text() == "hello café"
        assert not (first / "probe.md").exists()

        read = await call("file_read", file="probe.md")
        assert read.success and "hello café" in read.output
        edited = await call("file_edit", file="probe.md", find="hello", replace="goodbye")
        assert edited.success, edited.error
        assert (second / "probe.md").read_text() == "goodbye café"
        found = await call("file_find", pattern="*.md")
        assert found.success and "probe.md" in found.output
        outside = await call("file_create", file=str(first / "outside.md"), content="no")
        assert not outside.success
        assert not (first / "outside.md").exists()
        assert executor.file_ops_executor._backup_root() == tmp_path / "data" / "second" / "backups"

        missing = await call("workspace_set", path=str(tmp_path / "missing"))
        assert not missing.success
        again = await call("file_create", file="again.md", content="again")
        assert again.success and (second / "again.md").exists()
        assert (await call("workspace_set", path=str(second))).success
        assert (await call("file_read", file="again.md")).success

    asyncio.run(run())
